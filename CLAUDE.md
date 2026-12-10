# PackSafe

PackSafe is a local, evidence-linked travel compliance graph built on Relate.
The main demo compares lithium battery rules across airlines and dates.
The existing workbench also supports transit, liquids, medication, Split-Pack,
route discovery, graph exploration, and a Cypher console.

## Start here

Use a stable Python 3.11+ environment with `requirements.txt` installed.
See [README.md](README.md) for setup and [docs/JUDGES.md](docs/JUDGES.md)
for the browser walkthrough and verification details.

```bash
python -m src.cli route-diff --input data/demo_power_bank_2027.json
python -m src.engine.impact_demo
```

The first command compares a hypothetical 120 Wh carry-on power bank: Qantas
returns `ban`, Singapore Airlines returns `airline_approval`, and each decision
includes its rule, quotation, and graph path. The second creates temporary
example trips and shows the Qantas case changing from `VERIFY_OFFICIAL_PORTAL`
to `ban` across the rule's 2027-01-01 start date.

The Singapore Airlines source was checked in 2026 and may change before 2027;
the Qantas notice does not establish the policy before its stated start date.
The examples are not flight schedules or travel clearance.

## How it works

- `src/engine/queries.json`: parameterized Cypher shared by Python and WASM.
- `src/engine/`: itinerary evaluation, route comparison, rule impact, and
  rollback-based packing previews.
- `src/mcp_server/server.py`: domain MCP tools; extended tools include route
  comparison and rule impact.
- `web/`: browser workbench and Relate WASM runtime.
- `data/rules/`, `data/evidence_cache/`, and `store/packsafe.seed.rl`: rule
  sources, retained evidence, and the clean embedded graph.

The date-impact scan is read-only and limited to directly sourced airline rules
with a stated start date. It is not a complete version history or proof that
one rule uniquely caused a change in the overall outcome.

## Verification

```bash
bash scripts/judge-demo.sh --quick
bash scripts/judge-demo.sh
```

The full script runs evidence and synchronization checks, informational
historical regressions, WASM parity, and pytest. It requires Node.js; the
hybrid-ingestion test downloads an embedding model on first use. Interpret
coverage, selective accuracy, and abstentions separately: a verification
request is not permission. Evaluation details and limitations are in
[README.md](README.md#evaluation) and
[docs/faa_checkpoint_report.md](docs/faa_checkpoint_report.md).
