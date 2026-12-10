# PackSafe Demo Script

Working draft. Verify the checkout, displayed results, and any hosted
deployment before recording. The flights below are hypothetical examples,
not scheduled services, booking advice, or travel clearance.

## 1. The Problem

**Visual:** Show one 120 Wh power bank in carry-on baggage and two alternative
SYD to SIN itineraries.

**Voiceover:**

> "A power bank does not have one universal answer. The operating airline,
> battery capacity, baggage location, and travel date can change which policy
> applies. PackSafe helps travel assistants trace those facts to their sources."

## 2. Compare The Same Bag

**Visual:** From the repository root, run:

```bash
python -m src.cli route-diff --input data/demo_power_bank_2027.json
```

Show `2027-01-02`, the two route names, their decisions and graph paths. The
output is long; use a JSON viewer or search for `overall_action` and `graph_path`.

**Voiceover:**

> "For this hypothetical 2027 trip, the Qantas policy in the graph prohibits
> a power bank over 100 watt-hours. The recorded Singapore Airlines policy
> requires prior airline approval. PackSafe shows the decision and the path
> from airline to rule to source; it evaluates each candidate in a rolled-back
> transaction."

**On-screen clarification:** The Qantas future date is explicitly stated in
its source. The Singapore Airlines policy was checked on 2026-12-10, has no
known effective date, and may change before 2027. Approval is not guaranteed.

## 3. A Rule Takes Effect

**Visual:** Run `python -m src.engine.impact_demo`. Show the 2027 effective
date, the five-edge path, and the 120 Wh trip changing from
`VERIFY_OFFICIAL_PORTAL` to `ban`.

**Voiceover:**

> "A reverse graph walk finds saved trips on the affected airline, then checks
> their baggage against the rule on either side of its stated start date.
> Before that date, this evidence does not establish permission."

**On-screen clarification:** This example uses a temporary graph with invented
trips. Other date-sensitive rules may also affect the overall result. This is
not a complete version-history or causal-attribution system.

## 4. Transit And A Safe Stop

**Visual:** Open the local browser workbench and set the default example's
trip date to 2026-12-10. Toggle the Singapore baggage recheck off and back on,
then inspect the newly added checkpoint. Preview
moving the checked spare battery to carry-on with Auto-Fix; show the remaining
`VERIFY_OFFICIAL_PORTAL` result.

**Voiceover:**

> "A recheck introduces another screening checkpoint. Moving a prohibited
> checked spare battery can remove that ban, but it does not establish that
> the entire trip is safe. Where a carrier policy or other fact is missing,
> PackSafe stops and asks for official verification."

**On-screen clarification:** The default workbench contains additional
non-battery items and unresolved checks. The local checkout and hosted page
may differ until the latter is deployed.

## 5. What The Numbers Mean

**Visual:** Show [the FAA checkpoint report](./faa_checkpoint_report.md):
21/58 coverage, 21/21 agreement on answered cases, 0/36 false allows under
the report's definition.

**Voiceover:**

> "Coverage is still limited. These battery variants were derived from one FAA
> FAQ used during development; they are not independently annotated or
> representative. An unanswered case is not proof of safety."

**On-screen clarification:** A chemistry assumption was clarified after the
first evaluation, and the engine does not model all label assumptions.

## 6. Reproduce

**Visual:** Show the checkout, `data/rules/`, retained source snapshots, and:

```bash
bash scripts/judge-demo.sh
```

**Voiceover:**

> "The local Relate graph powers the Python interface, MCP tools, and browser
> workbench. Run the verification script to inspect evidence checks, historical
> regressions, browser parity, and the test suite."

**On-screen clarification:** Tests do not prove policy completeness or current
legal validity. The historical 36-case strict gate remains unmet.
