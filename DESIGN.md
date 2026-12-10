# Design System — PackSafe Web Workbench

## 1. Visual World & Mode

- **Surface Mode**: `Operate` (`web/index.html`)
- **Pinned Direction**: **Direction A — Boarding Pass & Customs Manifest**
- **Thesis**: Multi-leg aviation security and destination customs compliance modeled as an authentic flight manifest and customs clearance sheet rather than a generic blue developer SaaS dashboard. Traveler route, `Carry-On` / `Checked` baggage trays (`Split-Pack`), and the causal verdict stamp sit center-stage in a 2-column Operate workspace; raw 16-label graph counts and preset Cypher queries live in a collapsible secondary drawer.

## 2. Color Tokens

### Light Mode (Thermal Ticket Stock)

| Role | Token | Value | Notes |
|---|---|---|---|
| Canvas | `--bg-canvas` | `#F2F4F7` | Crisp thermal ticket stock |
| Manifest Surface | `--bg-surface` | `#FFFFFF` | Boarding pass & customs slip sheet |
| Stub / Inset | `--bg-inset` | `#ECEFF3` | Tear-off stub, baggage trays, checkpoint strip |
| Top Status Strip | `--bg-banner` | `#121417` | Jet Ink utility bar |
| Primary Ink | `--text-primary` | `#121417` | Jet Ink |
| Secondary Ink | `--text-secondary` | `#3A3D42` | Body & labels |
| Muted Ink | `--text-muted` | `#525866` | Metadata & timestamps (≥4.5:1 on Ticket Stock) |
| Primary Accent | `--accent` / `--accent-hover` | `#D95D1E` / `#B84A13` | IATA Alert Orange |
| Customs Cleared | `--emerald` / `--emerald-text` | `#0E7C5B` / `#0A6147` | Customs Cleared Emerald |
| Prohibited / Ban | `--status-err` / `--status-err-text` | `#B91C1C` / `#991B1B` | Ban stamps and ban decision rows |
| Hold / Verify | `--status-warn` / `--status-warn-bg` | `#B34510` / `#FDECE3` | `VERIFY_OFFICIAL_PORTAL` rows: neutral inset with orange hold outline, never ban red |

### Dark Mode (Night Tarmac, `[data-theme="dark"]`)

- Canvas `#111316`, Surface `#191C21`, Inset `#1E2229`, Primary Ink `#F2F0E8`, IATA Alert Orange `#F07436`, Customs Cleared Emerald `#22B588`.
- Toggled via `#btn-theme-toggle` and persisted in `localStorage("packsafe-theme")`.

## 3. Typography & Browser Surfaces

- **Self-hosted Sans**: `"Barlow"` (`400, 500, 600, 700` `.woff2` in `web/vendor/fonts/`, `font-display: swap`), falling back to `"Inter", "Segoe UI", system-ui, -apple-system, BlinkMacSystemFont, sans-serif` (100% offline-safe, zero external CDN dependency).
- **Self-hosted Monospace**: `"JetBrains Mono"` (`400, 500, 600, 700` `.woff2` in `web/vendor/fonts/`, `font-display: swap`), falling back to `"IBM Plex Mono", "Cascadia Code", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` for 3-letter IATA codes (`PEK → SIN → LHR`), flight numbers, `RuleTier` IDs, `decisive_edges`, and Cypher console.
- **Role Scale**: `--type-display` (`1.5rem`), `--type-title` (`1.25rem`), `--type-heading` (`1rem`), `--type-subheading` (`0.9375rem`), `--type-body` (`0.875rem`), `--type-label` (`0.8125rem`), `--type-meta` (`0.75rem`), `--type-micro` (`0.75rem` floor for uppercase manifest tags); prose descriptions capped at `max-width: 68ch`.
- **Dark-Mode Perceptual Compensation**: `[data-theme="dark"]` increases body/reading line-height (`1.5` → `1.58`, `1.55` → `1.64`) and tracking (`--tracking-body: 0.012em`, `--tracking-label: 0.055em`, `--tracking-mono: 0.015em`) to counter light-on-dark halation.
- **Browser surfaces**: `tabular-nums` on counts/latencies, themed `::selection`, `:focus-visible` rings, `scrollbar-color`, and `text-underline-offset: 0.2em`.

## 4. Layout & Components

- **Top Status Strip**: Store path, WASM init latency, node/rel counts, theme toggle, JSON snapshot export, store reload.
- **Manifest Header**: PackSafe notched boarding-pass & delta-aircraft stamp emblem (matching 16px `<link rel="icon">` favicon and 24px `.brand-icon`), 3-Act Guided Tour (`Act 1`, `Act 2`, `Act 3`), and Workbench Mode Tabs (`Manifest & Split-Pack`, `Graph Explorer`, `Cypher Console`).
- **Boarding Pass Ticket (`.boarding-pass`)**: Full-width ticket silhouette with a `12px` thermal-ticket paper margin (`8px` on mobile), rounded inner ticket body (`overflow: hidden`), Jet Ink / IATA Orange band (`min-height: 44px`), SVG flight-path arc (`#route-map-wrap`) with `AIRSIDE` / `LANDSIDE` checkpoint strip, semicircular tear-off notches (`top: -9px` / `bottom: -9px`) aligned to the vertical dashed perforation, and `264px` tear-off Customs Stub (`PAX`, `ROUTE`, `RISKS`, and Code128-style SVG barcode `#manifest-barcode-svg`).
- **2-Column Operate Grid (`.manifest-grid`, `1.12fr : 1fr`)**:
  - **Left Column**: Interactive `Carry-On` / `Checked` baggage trays (`#section-split-pack`, container-aware `repeat(auto-fit, minmax(230px, 1fr))`) with `SUB_UNIT_OF` `Split →` and `Move →` actions.
  - **Right Column**: Customs Clearance Slip (`#compliance-hero-banner` with tilted SVG rubber-stamp seals `BAN` / `HOLD · VERIFY` / `PRE-APPROVAL` / `CLEARED`), Aggregation Violations, `UNVERIFIED ADVISORIES`, scannable Decisions list (`#decisions-list-wrap`; official sources and residual fix checks collapsed behind `<details>`) with progressive-disclosure `<details class="decision-proof">` for causal edges/evidence/graph paths, and Evidence Guardrails (`#section-evidence`).
- **Responsive**: Wraps the 3-Act tour strip cleanly and collapses `.manifest-grid` / `.graph-stage` / `.schema-drawer__body` to single-column at `≤1080px`; stacks the Customs Stub below the ticket at `≤900px`; compacts the top status strip, stacks trays/forms, and enforces `32px` minimum button heights at `≤720px` with zero horizontal overflow at `390×844`.
- **Accessibility**: `.skip-link`, `#main-content` landmark, `role="tablist"`/`tabpanel`, `aria-live="polite"`, keyboard SVG pan/zoom, and `prefers-reduced-motion` support.
- **Route Compare tab**: sourced example buttons lead (`120 Wh · QF vs SQ, 2027` primary, `3 × 74 Wh · SQ vs BA` secondary) and fill the Route A/B form; the policy-start-date panel offers a one-click example trip. Own-route comparison is a secondary action.
