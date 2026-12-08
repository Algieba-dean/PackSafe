# PackSafe 60-Scenario Pre-Registered Benchmark Report

- **Benchmark Lock SHA-256**: `b18d3e9b53de9752e63e146e3afd29a85b48ba1a5ef3ee49ab8d5b2894888e0f`
- **Scenarios**: 60

| Arm | Passed | Accuracy | 95% Wilson CI | False-Allow Hallucinations |
|---|---:|---:|---:|---:|
| Arm 1 (Flat Single-Leg Baseline) | 51/60 | 85.0% | (0.7389, 0.919) | 9 |
| Arm 2 (Raw Single-Hop Cypher) | 39/60 | 65.0% | (0.5236, 0.7583) | 21 |
| Arm 3 (PackSafe Domain MCP) | 60/60 | 100.0% | (0.9398, 1.0) | 0 |

- **McNemar (Arm 3 vs Arm 1)**: `b=9, c=0, p=0.00390625`
- **McNemar (Arm 3 vs Arm 2)**: `b=21, c=0, p=9.5e-07`
- **Compact MCP Payload Reduction**: `29.84%`
