# PackSafe 60-Scenario Pre-Registered Benchmark Report

- **Benchmark Lock SHA-256**: `0345ced5cd65fa256e76d2451c8e9c6f3b46a1d4d88a15c2bd4640ea2373bbc5`
- **Scenarios**: 60

| Arm | Passed | Accuracy | 95% Wilson CI | False-Allow Hallucinations |
|---|---:|---:|---:|---:|
| Arm 1 (Flat Single-Leg Baseline) | 48/60 | 80.0% | (0.6822, 0.8817) | 12 |
| Arm 2 (Raw Single-Hop Cypher) | 36/60 | 60.0% | (0.4737, 0.7143) | 24 |
| Arm 3 (PackSafe Domain MCP) | 60/60 | 100.0% | (0.9398, 1.0) | 0 |

- **McNemar (Arm 3 vs Arm 1)**: `b=12, c=0, p=0.00048828`
- **McNemar (Arm 3 vs Arm 2)**: `b=24, c=0, p=1.2e-07`
- **Compact MCP Payload Reduction**: `33.38%`
