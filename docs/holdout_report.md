# PackSafe 8-Case Independent Holdout & Same-Evidence Comparison

Evaluates 4 adversarial categories (`recheck_baggage` toggle pairs, hub/carrier swaps + template stop, twin-device split isolation, and 2-step re-pack / unsolvable >160Wh) using a single scorer over `store/packsafe.seed.rl`.

| Arm | Exact Match | False Allow | False Ban | Proper Abstain | Checkpoint & Evidence Match | Fix Executed Cleanly | Post-Fix New Conflicts |
|---|---|---|---|---|---|---|---|
| **1. Single-Hop Ablation** | 3/8 | 2/8 | 0/8 | 0/2 | 1/8 | 0/2 | 0/2 |
| **2. Strong Same-Evidence Baseline** | 7/8 | 0/8 | 0/8 | 1/2 | 8/8 | 0/2 | 0/2 |
| **3. PackSafe Relate Graph + Solver** | 8/8 | 0/8 | 0/8 | 2/2 | 8/8 | 3/3 | 0/3 |

## Honest Failure & Boundary Disclosure
- **Single-Hop Ablation**: Misses intermediate `Transit` checkpoints, `IN_BLOC`, and `SUB_UNIT_OF` component rules.
- **Strong Same-Evidence Baseline**: Reads all legs, components, and `primary_excerpt` tiers, so it improves over single-hop on static checks, but cannot execute stateful `SUB_UNIT_OF` splits (`ho_05`) or transaction-verified 2-step re-packing (`ho_06`) and lacks per-checkpoint airside vs. landside `recheck_baggage` isolation (`ho_01`).
- **PackSafe Graph Engine**: Explicitly stops at `VERIFY_OFFICIAL_PORTAL` on `ho_04` (Sri Lanka customs lacks `primary_excerpt`) and `ho_08` (unknown `recheck_baggage`), and returns `no_reliable_plan` on `ho_07` (`200Wh > 160Wh` with `allow_drop=false`).
