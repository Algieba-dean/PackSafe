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
| **Total Elapsed Time** | 0.91s |

## Per-Case Results

| Case ID | Title | Status | Duration |
| :--- | :--- | :--- | :--- |
| `CASE-01` | Carry-on liquid bottle over 100ml | PASS | 19.55ms |
| `CASE-02` | Carry-on liquids aggregate over 1000ml | PASS | 164.11ms |
| `CASE-03` | Lithium battery <=100Wh falls back to IATA allow | PASS | 12.85ms |
| `CASE-04` | Lithium battery 100-160Wh requires airline approval | PASS | 12.95ms |
| `CASE-05` | Lithium battery over 160Wh is banned | PASS | 13.96ms |
| `CASE-06` | Controlled prescription medication entering SG | PASS | 13.71ms |
| `CASE-07` | Transit airside with recheck_baggage=false | PASS | 16.66ms |
| `CASE-08` | Transit airside with recheck_baggage=true | PASS | 15.58ms |
| `CASE-09` | Transit landside triggers customs_landside for both bags | PASS | 18.1ms |
| `CASE-10` | Unknown item resolves to VERIFY_OFFICIAL_PORTAL | PASS | 17.67ms |
| `CASE-11` | Split-Pack detaches drone battery to carry-on without ghost double-count | PASS | 31.69ms |
| `CASE-12` | Split-Pack on one of two identical drones leaves second battery banned in checked | PASS | 30.33ms |
| `CASE-13` | Split-Pack move relocates 120ml liquid from carry-on to checked | PASS | 173.33ms |
| `CASE-14` | Unverified rule (verify=false) surfaces ADVISORY without overriding ban | PASS | 19.46ms |
| `CASE-15` | Unverified rule (verify=false) does not override pre_approval_required | PASS | 25.34ms |
| `CASE-16` | Verified exception rule (verify=true) overrides baseline and traces to Evidence | PASS | 26.93ms |
| `CASE-17` | Dual-domain conflict selects strictest Airline rule over Country/IATA allow | PASS | 22.26ms |
| `CASE-18` | Airline overrides 100-160Wh while 80Wh falls back to IATA 0-100Wh | PASS | 18.18ms |
| `CASE-19` | Session reset clears transient nodes while preserving agent_learned + Evidence | PASS | 177.41ms |
| `CASE-20` | 4-leg mixed transit with EU Bloc 3-hop (FRA -> DE -> EU) and per_trip aggregation | PASS | 25.62ms |
