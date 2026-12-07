# PackSafe Fixed-Seed Evaluation Report

> Generated from `store/packsafe.seed.rl` via `python -m src.eval --db store/packsafe.work.rl --json` (zero external paid API keys). Full machine-readable output: [eval_report.json](./eval_report.json).

## Summary Metrics

| Metric | Value |
| :--- | :--- |
| **Cases Passed** | 20/20 (100.0%) |
| **False Negative Rate (Hazards / Controlled Meds)** | 0/15 (0.0%) |
| **False Positive Rate** | 0 (0.0%) |
| **Source Traceability** | 20/20 (100.0%) |
| **Scope Matrix Match** | 20/20 (100.0%) |
| **Total Elapsed Time** | 0.51s |

## Per-Case Results

| Case ID | Title | Status | Duration |
| :--- | :--- | :--- | :--- |
| `CASE-01` | Carry-on liquid bottle over 100ml | PASS | 20.55ms |
| `CASE-02` | Carry-on liquids aggregate over 1000ml | PASS | 14.5ms |
| `CASE-03` | Lithium battery <=100Wh falls back to IATA allow | PASS | 14.32ms |
| `CASE-04` | Lithium battery 100-160Wh requires airline approval | PASS | 14.37ms |
| `CASE-05` | Lithium battery over 160Wh is banned | PASS | 14.73ms |
| `CASE-06` | Controlled prescription medication entering SG | PASS | 13.29ms |
| `CASE-07` | Transit airside with recheck_baggage=false | PASS | 17.13ms |
| `CASE-08` | Transit airside with recheck_baggage=true | PASS | 17.34ms |
| `CASE-09` | Transit landside triggers customs_landside for both bags | PASS | 17.15ms |
| `CASE-10` | Unknown item resolves to VERIFY_OFFICIAL_PORTAL | PASS | 13.53ms |
| `CASE-11` | Split-Pack detaches drone battery to carry-on without ghost double-count | PASS | 26.18ms |
| `CASE-12` | Split-Pack on one of two identical drones leaves second battery banned in checked | PASS | 25.88ms |
| `CASE-13` | Split-Pack move relocates 120ml liquid from carry-on to checked | PASS | 24.14ms |
| `CASE-14` | Unverified rule (verify=false) surfaces ADVISORY without overriding ban | PASS | 20.56ms |
| `CASE-15` | Unverified rule (verify=false) does not override pre_approval_required | PASS | 24.68ms |
| `CASE-16` | Verified exception rule (verify=true) overrides baseline and traces to Evidence | PASS | 24.55ms |
| `CASE-17` | Dual-domain conflict selects strictest Airline rule over Country/IATA allow | PASS | 23.49ms |
| `CASE-18` | Airline overrides 100-160Wh while 80Wh falls back to IATA 0-100Wh | PASS | 19.7ms |
| `CASE-19` | Session reset clears transient nodes while preserving agent_learned + Evidence | PASS | 64.97ms |
| `CASE-20` | 4-leg mixed transit with EU Bloc 3-hop (FRA -> DE -> EU) and per_trip aggregation | PASS | 32.98ms |

## Baseline Comparison (Flat Keyword Lookup vs. Relate Graph)

> Generated via `python -m src.eval.baseline_vs_graph --db store/packsafe.seed.rl`.

| Metric / Category | Flat Single-Leg Keyword Baseline | PackSafe Relate Graph Engine |
| :--- | :--- | :--- |
| **Overall Pass Rate** | 0/20 (0.0%) | **20/20 (100.0%)** |
| **False Negative Rate (Hazards / Meds)** | 8/15 (53.33%) | **0/15 (0.0%)** |
| **False Positive Rate** | 1/5 (20.0%) | **0/5 (0.0%)** |
| **Scope Matrix Match** | 0/20 (0.0%) | **20/20 (100.0%)** |
| `multi_leg_recheck` (`CASE-07..09, 20`) | 0/4 | **4/4** |
| `anti_ghost_split_pack` (`CASE-11..13`) | 0/3 | **3/3** |
| `interval_and_aggregation` (`CASE-02, 04, 05, 18, 20`) | 0/5 | **5/5** |

## Independent Pure-Python Oracle Cross-Check

> Generated via `python -m src.eval.oracle` (`PurePythonOracle`, zero Cypher / zero Relate DB).

- **Cross-check result:** **10/10 scenarios matched** (`all_matched: true`), covering multi-leg `recheck_baggage` (`true`/`false`), EU 3-hop landside customs, `>1000ml` liquid aggregation, `100-160Wh` airline approval, `>160Wh` lithium ban, `e_cigarette` checked ban, controlled medication destination customs (`AE`), and `VERIFY_OFFICIAL_PORTAL` unknown-item refusal.
