# PackSafe 60-Scenario Versioned / Checksum-Locked Benchmark Report

- **Benchmark Lock SHA-256**: `b18d3e9b53de9752e63e146e3afd29a85b48ba1a5ef3ee49ab8d5b2894888e0f`
- **Scenarios**: 60

| Arm | Passed | Accuracy | 95% Wilson CI | False-Allow Hallucinations |
|---|---:|---:|---:|---:|
| Arm 1 (Flat Single-Leg Baseline) | 30/60 | 50.0% | (0.3774, 0.6226) | 9 |
| Arm 2 (Raw Single-Hop Cypher) | 30/60 | 50.0% | (0.3774, 0.6226) | 21 |
| Arm 3 (PackSafe Domain MCP) | 60/60 | 100.0% | (0.9398, 1.0) | 0 |

- **McNemar (Arm 3 vs Arm 1)**: `b=30, c=0, p=1.86e-09`
- **McNemar (Arm 3 vs Arm 2)**: `b=30, c=0, p=1.86e-09`
- **Compact MCP Payload Reduction**: `38.17%`
