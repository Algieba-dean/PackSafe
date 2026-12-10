# PackSafe and Relate MCP: Reproducible Session

This is a scripted MCP client session, not a recorded conversation with an
agent. It opens a temporary copy of the seed, connects to the native Relate
server and the PackSafe domain server over stdio, and deletes only that
temporary copy when the session ends.

## Run

Install the project dependencies and Relate CLI **1.6.0**, then run from the
repository root:

```bash
python scripts/mcp_route_demo.py
# Or specify the CLI explicitly:
python scripts/mcp_route_demo.py --relate /path/to/relate
```

Relate CLI 1.5.0 cannot read the 1.6.0 snapshot format used by this repository.

## Client Configuration

Replace the paths with absolute paths on your machine. Use a disposable copy
for the domain server if you plan to call mutating tools.

```json
{
  "mcpServers": {
    "relate-native": {
      "command": "/absolute/path/to/relate",
      "args": ["serve", "--mcp", "stdio", "--read-only", "--database", "/absolute/path/to/PackSafe/store/packsafe.seed.rl"],
      "env": {"DO_NOT_TRACK": "1"}
    },
    "packsafe": {
      "command": "/absolute/path/to/python",
      "args": ["-m", "src.mcp_server", "--db", "/absolute/path/to/a-disposable-copy.rl", "--no-hybrid", "--extended"],
      "env": {"PYTHONPATH": "/absolute/path/to/PackSafe"}
    }
  }
}
```

The native server exposes `read_cypher` and `get_schema` for graph
exploration; `--read-only` prohibits writes. The domain server provides five
core tools and, with `--extended`, eight additional tools including
`compare_routes`, `discover_routes`, `rule_impact` and `solve_minimal_packing_fix`. Other domain tools can mutate
their selected database; use a copy unless those writes are intended.

`rule_impact` is read-only. It accepts `rule_id`, `before_date`, `after_date`
and an optional `max_candidates`; it evaluates saved trip/traveler pairs around
a directly sourced airline rule's stated start. For a reproducible temporary
example, run `python -m src.engine.impact_demo`. Verification before the
start is not evidence of prior permission, and other date-sensitive rules may
also affect the overall result. It is not a complete rule-version history.

## Actual Tool Calls

The following summary was produced by `scripts/mcp_route_demo.py` on
2026-12-10 with Relate CLI and `relate-db` 1.6.0. The script prints the full
tool names, selected rule fields, and comparison summary.

First, native `read_cypher` queries the SQ rule and its `BACKED_BY` evidence:

```cypher
MATCH (a:Airline {code:$airline})-[:ENFORCES]->(r:RuleTier {id:$rule})-[:BACKED_BY]->(e:Evidence)
RETURN a.code AS airline, r.id AS rule_id, r.max_qty_per_person AS max_qty,
       e.source_url AS source, e.exact_quote AS quote
```

Parameters are `{"airline":"SQ","rule":"sq_pb_carry_0_100"}`. The returned
row identifies `max_qty: 2` and the official
[Singapore Airlines baggage page](https://www.singaporeair.com/en_UK/sg/travel-info/baggage/baggage-restrictions/).
Its excerpt begins: "Maximum of 2 power banks per passenger. Any additional
power banks will not be allowed."

Next, PackSafe's `compare_routes` receives
[`data/demo_route_diff.json`](../data/demo_route_diff.json), containing three
74 Wh power banks and two illustrative SIN-LHR candidates. The observed
summary is:

```json
{
  "route_actions": ["ban", "VERIFY_OFFICIAL_PORTAL"],
  "checkpoint_differences": 1,
  "path_relationships": ["ENFORCES", "BACKED_BY"]
}
```

The second result is **not clearance**. The graph has no selected
source-backed BA quantity rule for this scenario. These candidate flights are
illustrative and the graph does not validate schedules or ticket availability.
The current SQ page was retrieved on 2026-12-10 and does not state when the
two-bank cap began; earlier travel dates must not be inferred from it.

The same client also calls `discover_routes` with
[`data/demo_discover_routes.json`](../data/demo_discover_routes.json). In this
invented network, the example `SIN -> SYD` is excluded by the modeled SQ
power-bank quantity rule. The synthetic connections and itineraries are rolled
back; the graph does not establish that the airline operates this flight.
