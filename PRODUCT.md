# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Primary users**: International travelers (multi-leg flights with transit recheck or customs boundaries) and travel/airline support agents checking baggage, battery, liquid, and medication compliance before departure.
- **Secondary evaluators**: Relate by Neo4j Hackathon judges inspecting graph reasoning, live Relate WASM writes (`Split-Pack`, `Custom Trip`, `Evidence Guardrails`), and Cypher query parity.

## Product Purpose

PackSafe is a local-first, dual-domain travel compliance reasoning workbench powered by Relate v1.5.0. It detects multi-leg aviation security and destination customs conflicts across itineraries, lets users resolve violations via `SUB_UNIT_OF` `Split-Pack` item/component relocation, and enforces strict separation between verified rules and unverified traveler advisories.

## Positioning

Unlike flat single-leg keyword checklists, PackSafe models dual-domain rules (Airside Security vs. Landside Customs), transit `recheck_baggage` boundaries, half-open `RuleTier` intervals `(min_val, max_val]`, and anti-ghost `SUB_UNIT_OF` detachment identically across Python (`relate-db==1.6.0`) and Browser `@relate/relate-wasm@1.6.0`.

## Operating Context

- Runs 100% client-side in the browser on an in-memory WASM copy (`web/seed/packsafe.demo.cypher`, mirroring `store/packsafe.rl`: `17.5 MB` with precomputed 384-dim embeddings; `4.2 MB` graph-only, `6,035` seed nodes / `6,932` relationships; `6,049` nodes / `6,955` relationships in demo cartridge) with zero external paid API keys.
- Core user tasks: (1) inspect multi-leg itinerary verdicts, (2) move/split removable components (`Split-Pack`) or build a 1–8 leg custom trip, (3) test verified vs. unverified evidence guardrails, (4) inspect minimal causal graph paths and Cypher console output.

## Capabilities and Constraints

- **Must preserve**: Existing WASM engine parity (`src/engine/queries.json` 42-query contract), `Split-Pack` (`SUB_UNIT_OF`), `ADVISORY` (`verify=false`) vs. `exception` (`verify=true`) guardrails, `VERIFY_OFFICIAL_PORTAL` fallback, and JSON snapshot export.
- **Constraint**: Do not modify backend/WASM logic or invent commercial/benchmark claims; visual redesign only when implementation begins.

## Brand Commitments

- **Pinned Direction**: Direction A —「国际登机牌与海关放行单 · Boarding Pass & Customs Manifest」 (Thermal ticket paper `#F2F4F7`, Jet Ink `#121417`, IATA Alert Orange `#D95D1E`, Customs Cleared Emerald `#0E7C5B`, perforated dividers, monospace 3-letter IATA route codes `PEK → SIN → LHR`, stamp-style verdict badges).

## Evidence on Hand

- `store/packsafe.rl` (`17.5 MB`) & `store/packsafe.seed.rl` (`17.5 MB`)
- `web/verify_wasm.mjs` (verified passing on `@relate/relate-wasm@1.6.0`)
- `docs/eval_report.md` (20/20 eval cases, 0.51s)
- `docs/workbench-preview.png` (incumbent UI capture)

## Product Principles

1. **Decision-first clarity**: Put the traveler's itinerary, baggage trays, and verdict front-and-center; keep raw database label counts secondary.
2. **Epistemic honesty**: Never let unverified advisories override official rules; surface missing rules as explicit stop-and-verify cards.
3. **Live causal proof**: Every `Split-Pack` or evidence toggle must visibly show the before/after verdict delta and the minimal graph edges responsible.

## Accessibility & Inclusion

- Maintain semantic landmarks, `.skip-link`, `role="tablist"`/`tabpanel`, `aria-live="polite"` status updates, `:focus-visible` rings, keyboard SVG pan/zoom, `prefers-reduced-motion`, and mobile responsiveness (`390x844`).
