# PackSafe 8-Case Adversarial Holdout & Same-Evidence Comparison

Evaluates 4 adversarial categories (`recheck_baggage` toggle pairs, hub/carrier swaps + template stop, twin-device split isolation, and 2-step re-pack / unsolvable >160Wh) using a single scorer over `store/packsafe.seed.rl`.

## 1. Static Checkpoint & Evidence Evaluation

| Arm | Exact Match | False Allow | False Ban | Proper Abstain | Expected Rule IDs Present | Per-Checkpoint Accuracy |
|---|---|---|---|---|---|---|
| **1. Single-Hop Ablation** | 6/8 | 1/8 | 0/8 | 0/2 | 1/8 | N/A |
| **2. Strong Same-Evidence Baseline** | 7/8 | 0/8 | 0/8 | 1/2 | 8/8 | N/A |
| **3. PackSafe Relate Graph + Solver** | 8/8 | 0/8 | 0/8 | 2/2 | 8/8 | 10/10 |

## 2. Re-Pack & Proper-Stop Execution

| Arm | Fix Executed Cleanly | Proper Stop (`no_reliable_plan`) | Post-Fix New Conflicts |
|---|---|---|---|
| **1. Single-Hop Ablation** | N/A | N/A | N/A |
| **2. Strong Same-Evidence Baseline** | N/A | N/A | N/A |
| **3. PackSafe Relate Graph + Solver** | 2/2 | 1/1 | 0/2 |

## 3. Paired Counterfactual Deltas

| Pair | Changed Factor | Expected Changed Checkpoints | Unchanged Preserved | Passed |
|---|---|---|---|---|
| `cf_recheck_toggle` | transit_to_next.recheck_baggage (false -> true) | `cp:leg1:SIN:transit_security:security_airside` | True | True |
| `cf_recheck_unknown` | transit_to_next.recheck_baggage (false -> null) | `cp:leg1:SIN:transit_fact_missing:all` | True | True |

## Honest Failure & Boundary Disclosure
- **Provenance Note**: `data/holdout_8.json` is an 8-case author-designed adversarial regression suite (including cases used during development/debugging) with explicit official source URLs and verification date (`2026-12-09`); baseline arms without re-pack execution are marked `N/A` rather than `0/N`.
- **Single-Hop Ablation**: Misses intermediate `Transit` checkpoints, `IN_BLOC`, and `SUB_UNIT_OF` component rules.
- **Strong Same-Evidence Baseline**: Reads all legs, components, and `primary_excerpt` tiers (`7/8` exact match), missing `ho_01` per-checkpoint airside vs. landside `recheck_baggage` isolation; marked `N/A` for re-pack & proper-stop execution.
- **PackSafe Graph Engine**: Explicitly stops at `VERIFY_OFFICIAL_PORTAL` on `ho_04` (Sri Lanka customs lacks `primary_excerpt`) and `ho_08` (unknown `recheck_baggage`), executes `2/2` re-packs cleanly (`ho_05`, `ho_06`), and scores `1/1` on Proper Stop (`ho_07`: `200Wh > 160Wh` with `allow_drop=false` -> `no_reliable_plan`).
