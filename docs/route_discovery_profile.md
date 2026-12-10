# Example Route Discovery: Query Profile

This is an invented 20-airport, 39-connection network, not flight schedules,
operating-airline data, or a list of bookable routes. Connections and trip
evaluations are rolled back in normal use. An absent path is not evidence
that no real route exists; a path not excluded by a modeled ban is not
clearance. Transit mode and baggage recheck remain unknown.

## Reproduce

Install Relate CLI and `relate-db` 1.6.0, then run:

```bash
python scripts/profile_route_discovery.py --relate /path/to/relate
python -m src.cli discover-routes --db store/packsafe.seed.rl --input data/demo_discover_routes.json
```

The profile script creates a temporary copy of the seed, adds the invented
connections to that copy, profiles the shared QPP in
`src/engine/queries.json`, and removes the temporary copy. It does not modify
the seed. The example uses `PEK -> LHR`, at most three legs and a limit of
51 paths.

## Observed Profile

On 2026-12-10, Relate CLI / Python 1.6.0 returned 20 paths. Five in-process
enumeration runs took 2.169, 1.935, 1.621, 1.328 and 1.626 ms. This timing
excludes creating the temporary edges and the separate compliance evaluations;
it is not an end-to-end latency claim or a scaling benchmark.

The native CLI's `PROFILE` reported:

```text
Operator        Rows   Time (ms)   Total (ms)   Db Hits   Nodes   Rels
ProduceResults    20       0.073        1.574         0
Expand            20       1.501        1.501        87       1     43
```

The `Expand` used the QPP walker with the path and simple-path filters. Results
and timings vary by machine and data. The script prints the complete plan.

## Evaluation Boundary

The QPP finds paths only. It does not evaluate regulations or filter unsafe
routes itself. Every returned path is passed to the same full compliance
engine used by route comparison in its own rolled-back transaction. A route
with any modeled ban, including an aggregate ban, is listed under `excluded`;
all others remain `not_excluded_by_modeled_ban`, with their verification stops
and obligations retained. The route cap may truncate results. This deliberate
two-stage design preserves the engine's temporal, evidence, transit and
cross-bag checks rather than claiming that a simplified traversal proves
travel feasibility.
