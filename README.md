# PackSafe

**An evidence-linked lithium battery policy graph for travel assistants.**

PackSafe checks a bag against the checkpoints in an itinerary. It connects
flight legs, airlines, transit facts, baggage, rule tiers, and source excerpts
in a local Relate graph. If the recorded evidence or traveler facts are not
sufficient, it returns `VERIFY_OFFICIAL_PORTAL` rather than guessing.

> **Not travel clearance.** Policies can change, and a matching quotation does
> not prove its authenticity, applicability, or completeness. Check the current
> operating carrier and relevant authorities before traveling. The current
> product has limited verified coverage; see [Evaluation](#evaluation).

[Demo video (YouTube)](https://youtu.be/Ad8IC8N-iDA) | [Browser workbench](https://algieba-dean.github.io/PackSafe/) | [Judge guide](./docs/JUDGES.md) | [Source review](./docs/BATTERY_SOURCE_REVIEW.md)

## Use Case

A travel assistant needs to explain why the same power bank may be treated
differently on two operating carriers. PackSafe records the battery's capacity,
packing location and state, then traces each modeled decision to its rule and
source. The current focus is **spare lithium batteries and power banks**;
existing liquid and medication functionality remains experimental and is not
claimed as comprehensive.

### Try the battery comparison

From the repository root, after [setup](#setup-and-run):

```bash
python -m src.cli route-diff --input data/demo_power_bank_2027.json
```

The sample compares one 120 Wh power bank in carry-on baggage on two
illustrative SYD–SIN itineraries dated 2027-01-02:

| Candidate | Current modeled result | Evidence |
| --- | --- | --- |
| Qantas | `ban` | Its [published notice](https://www.qantas.com/en-au/baggage/dangerous-goods) prohibits power banks over 100 Wh from 2027-01-01. |
| Singapore Airlines | `airline_approval` | Its [reviewed policy](https://www.singaporeair.com/en_UK/sg/travel-info/baggage/baggage-restrictions/) requires prior approval for power banks over 100 Wh up to 160 Wh. |

The JSON output includes the checkpoint, rule ID, exact excerpt, and the
`Airline → RuleTier → Evidence` path. Each candidate runs in a transaction and
is rolled back. These are **hypothetical routes, not flight schedules or
bookable options**. Singapore Airlines' source does not guarantee its policy
will remain unchanged in 2027; check it again before travel. The Qantas source
also does not establish that the same power bank was allowed before 2027.
The recorded SQ approval process also requires documentary proof of UN 38.3
testing; an `airline_approval` result does not mean that this or any other
carrier requirement has been satisfied.

The browser's **Route Compare** tab has a separate example with three 74 Wh
power banks. It produces an SQ quantity ban versus a British Airways
verification stop; the latter is not permission.

### Find trips affected by a rule's start date

```bash
python -m src.engine.impact_demo
```

This creates three hypothetical trips in a temporary copy of the seed, then
scans them read-only. For the Qantas 2027 restriction, the 120 Wh Qantas trip
changes from `VERIFY_OFFICIAL_PORTAL` on 2026-12-31 to `ban` on 2027-01-01.
The output traces `Traveler → Itinerary → FlightLeg → Airline → RuleTier →
Evidence` and identifies the affected packed unit. The 74 Wh Qantas trip is
evaluated but does not select that rule; the SQ trip is outside the carrier
scan. No earlier Qantas permission is inferred.

For trips already saved in a local graph, use:

```bash
python -m src.cli rule-impact --db store/packsafe.work.rl \
  --rule-id qf_power_bank_carry_gt100_2027 \
  --before 2026-12-31 --after 2027-01-01
```

The extended MCP tool `rule_impact` and the browser's **Check a policy start
date** panel use the same approach. The browser analyzes trips in its current
in-memory graph; its **Add a Qantas 120 Wh trip and analyze** button adds one
hypothetical trip first. Scans are limited to 50 trip/traveler pairs by default and disclose
truncation. A rule must have exactly one direct airline and one evidence record
with an explicitly stated effective date. Other date-sensitive rules may also change an overall
outcome. The supplied dates are scenarios, not stored travel dates. This is
not a complete version history or causal change attribution.

## How It Uses Relate

- **Mode:** embedded, single-file Relate database (`store/packsafe.seed.rl`).
- **Graph:** `Itinerary → FlightLeg → Airline → RuleTier → Evidence`; airport,
  country and bloc paths express geographic rules. Baggage is modeled as
  `Traveler → Bag → PackedUnit → Item`, with `SUB_UNIT_OF` for detached parts.
- **Why relationships matter:** a rechecked bag can introduce another screening
  checkpoint; different carriers can attach different policy and evidence to
  the same item. Compare the returned paths rather than treating an airport or
  airline topology node as proof of policy coverage.
- **Transactions:** route comparisons and packing-fix previews evaluate
  temporary mutations and roll them back. Applying a proposed fix is a separate
  action. Relate handles graph traversal and transactions; Python and browser JS
  orchestrate decisions and aggregation using shared Cypher queries.
- **Portable runtimes:** Python CLI and MCP use `relate-db==1.6.0`; the browser
  uses `@relate/relate-wasm@1.6.0`. The browser uses exact/fulltext search;
  Python additionally supports optional hybrid embeddings.

The seed is a **5,051-node / 5,410-edge** graph. The
**5,066-node / 5,435-edge preloaded** demo includes an example trip. These
figures include topology for 248 countries, 248 airlines, 3,500 airports,
190 `RuleTier`s, and 641 catalog items. Topology is **not** verified policy
coverage or proof of an operating carrier. “Search proposes, relationships prove”
describes the graph trace, not proof of legal applicability.

## Setup And Run

Requires a stable Python 3.11+ release (not a pre-release), Node.js for the
WASM parity check, and network access for initial dependency installation.
The full suite's hybrid ingestion test also downloads its embedding model on
first use unless it is already cached.
Check `python3 --version` and select a stable interpreter if needed. From the
repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Battery route comparison, with evidence paths
python -m src.cli route-diff --input data/demo_power_bank_2027.json

# Compact recheck / rollback demonstration
bash scripts/judge-demo.sh --quick

# Full integration checks, including disclosed historical mismatches
bash scripts/judge-demo.sh
```

For Windows, create a virtual environment with `python -m venv .venv` and
activate it with `.venv\Scripts\Activate.ps1`. See
[the judge guide](./docs/JUDGES.md) for individual verification commands. To
serve the local browser workbench:

```bash
python -m http.server 8765
# Open http://localhost:8765/web/
```

The hosted browser link can lag the local checkout until deployment. The
browser demo uses a local WASM graph and does not require a paid API key.

### Agent Integration

The domain MCP server provides structured packing and compliance operations;
`--extended` includes route comparison, route discovery and the rollback
solver. It can mutate its working store. The native Relate MCP server can be
run read-only for graph inspection. See [the MCP session](./docs/mcp-session.md)
for commands, configuration and scope. A local database avoids a remote graph
server; data passed to an external agent or model provider may still leave the
machine, depending on that client.

## Evidence And Boundaries

- The store contains **31 `primary_excerpt` rule records** with text matched
  against retained excerpts and **158 unverified candidate rules**. Five matched
  IATA rules remain unverified for airline adoption and do not govern formal
  carrier decisions. Candidate rules are leads, not permissions.
- New airline source snapshots for Cathay Pacific, American Airlines and Air
  New Zealand are retained and hashed. Sources for several other carriers were
  inaccessible or did not expose readable policy; see
  [the source review](./docs/BATTERY_SOURCE_REVIEW.md).
- A rule with an unknown effective date is not applied to trips before its
  source-check date. The date-impact scan is limited to direct airline rules
  with a stated start; complete version history is not yet modeled.
- An installed device is not automatically a spare battery. Capacity,
  placement, state, quantity, itinerary, and relevant traveler facts matter;
  unsupported conditions or policies may still require verification.
- Verify evidence metadata and cached text with:

  ```bash
  python -m src.ingest.verify_evidence --cache --strict
  ```

  Text matching and SHA-256 checks do not independently authenticate a source
  or establish that a legal interpretation is correct or current.

## Evaluation

The [FAA-source checkpoint report](./docs/faa_checkpoint_report.md) contains
58 product/placement variants derived by the author from one FAA FAQ:
**21/58 coverage**, **21/21 agreement among answered cases**, and **0/36 false
allows** under that report's definition. The variants reuse the same source,
which was available during development; they are not independent or
representative. A chemistry assumption was clarified after the initial run.
The engine does not model every assumption in the labels.

The historical author-designed mixed regression has **3/24** exact matches
and 21 verification stops; its historical web-LLM subset has **2/12** exact
matches. Labels have unresolved audit issues and older LLM runs used a
different snapshot; they are not a fair head-to-head comparison. The historical
36-case strict gate does not pass. See [all results and limitations](./docs/real_world_comparison.md),
[the label audit](./docs/LABEL_AUDIT.md), and
[the 36-case report](./docs/internal_benchmark_36_report.json).

## Where The Data Lives

- [data/rules/](./data/rules/) and [data/items_catalog.json](./data/items_catalog.json): rule and item sources.
- [data/evidence_cache/](./data/evidence_cache/): excerpt records and selected compressed source snapshots.
- [store/packsafe.seed.rl](./store/packsafe.seed.rl): clean seed; [store/packsafe.rl](./store/packsafe.rl): preloaded example.
- [src/engine/queries.json](./src/engine/queries.json): shared parameterized Cypher; [schema.cypher](./schema.cypher): schema.
- [docs/JUDGES.md](./docs/JUDGES.md): reproduction and limitations; [docs/EVIDENCE_REVIEW.md](./docs/EVIDENCE_REVIEW.md): evidence decisions.

## Hackathon Submission & Disclosures (Relate by Neo4j Hackathon)

- **Demo Video (< 2 min, no login required):** [https://youtu.be/Ad8IC8N-iDA](https://youtu.be/Ad8IC8N-iDA)
- **Repository & Topics:** Public GitHub repository tagged with `relate` (required) and `relate-neo4j-hackathon` (recommended).
- **Zero-Key Core Execution:** All core features (Python engine, Relate single-file `.rl` store, MCP server, and in-browser `@relate/relate-wasm` workbench) run offline without any paid API keys. Any optional external LLM benchmark scripts require judges/users to supply their own provider API key.
- **Relate, Third-Party & AI Disclosures:** Built during the Relate by Neo4j Hackathon contest period (`Nov 11 – Dec 11, 2026`). Uses Relate (`relate-db` / `@relate/relate-wasm`), Python, Node.js, `mcp`, `pytest`, and `playwright`. **Antigravity** (AI coding assistant) was used during development for implementation, refactoring, and review, with all graph queries, rule provenance, and test gates verified locally and in CI.

Licensed under the [MIT License](./LICENSE).
