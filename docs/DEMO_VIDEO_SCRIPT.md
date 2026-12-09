> **[ARCHIVED / SUPERSEDED DRAFT]** — This script was drafted for an earlier snapshot and contains outdated claims (`100% evidence traceability`, `pre-registered`, `zero missed hazards`). For current verified numbers and the two-case showcase (`spare_drone_bat_77wh` real-rule move vs. `SYNTHETIC_DEMO_RULE` `SUB_UNIT_OF` split-pack), see [README.md](../README.md) and [docs/JUDGES.md](./JUDGES.md).

# PackSafe — 1:50 Hackathon Demo Video Script

> **Target Duration:** `1:50` (strictly under the 2:00 cap, modeled after the highest-impact patterns from `#1 WaterChain`, `#4 Witness`, `#11 BlastRadius`, `#13 Crosswalk`, and `#16 Ripple`).  
> **Key Rules:** English-only narration, captions, and UI; real live footage (no mockups); `0` copyrighted music.

---

## Beat-by-Beat Storyboard & Voiceover

### Beat 1 — The Multi-Hop Hook (0:00 – 0:20)
- **Visual:**
  - Clean title card: **PackSafe — Offline Travel Compliance Graph for AI Agents** (`Built on Relate by Neo4j · Zero Paid API Keys`).
  - Quick animated route comparison: `PEK -> SIN (recheck_baggage: true) -> LHR` with a Drone (detachable 130Wh battery) and Controlled Painkiller.
  - Side-by-side callout:
    - *Flat Single-Leg Checklist / Keyword Search*: Misses transit `recheck_baggage`, component detachment, and destination customs (`8/15` hazards missed).
    - *PackSafe + Relate Graph*: Propagates state across every leg, transit border, and `SUB_UNIT_OF` component (`0/15` missed).
- **Voiceover (VO):**
  > "Checklists check one flight at a time. International trips don't work that way. Pack a drone with a detachable battery or prescription medication on `PEK -> SIN -> LHR`, and a flat lookup misses transit re-check rules and destination customs. Meet PackSafe: an offline-first compliance graph built on Relate by Neo4j."

---

### Beat 2 — Live Relate WASM: Red Flag to Green Fix (0:20 – 0:48)
- **Visual:**
  - Screen recording of the live Browser Workbench (`https://algieba-dean.github.io/PackSafe/` or repo-root `python -m http.server`).
  - Show `PEK -> SIN -> LHR` loaded in **`Manifest & Split-Pack`**. Highlight the red violation badges (checked drone battery + `pre_approval_required` on controlled medication) and the sub-millisecond Relate WASM evaluation time.
  - Click **`Split-Pack`** (or **`Auto-Fix`**, calling out transactional rollback search) to detach the battery into `carry_on`.
  - Show the status flip from **RED (`BLOCKED` / Violation)** to **GREEN (`COMPLIANT`)** for the luggage, and briefly switch to **`Graph Explorer`** to show the new `(:PackedUnit)-[:SUB_UNIT_OF]->(:PackedUnit)` edge preventing ghost double-counting.
- **VO:**
  > "Watch PackSafe run live in the browser via Relate WASM—no backend server required. On `PEK -> SIN` with baggage re-check, the drone battery in checked luggage triggers a violation. One click on Split-Pack detaches the battery into carry-on via a `SUB_UNIT_OF` relationship. Relate recomputes in milliseconds, clears the bag, and never double-counts the detached cell."

---

### Beat 3 — Safety Guardrails & Evidence Provenance (0:48 – 1:12)
- **Visual:**
  - Toggle **`What-If (unverified)`** on the toolbar. Show an unverified rule (`verify=false`) surfacing as an **`ADVISORY`** notice—and explicitly show that it **never overrides** an official `ban` or `pre_approval_required`.
  - Then show a verified exception (`verify=true`, `override_mode: "exception"`) backed by an immutable `(:Evidence {source_url, quote, learned_at})` node.
  - Switch briefly to **`Cypher Console`** to show the shared parameterized Cypher query (`src/engine/queries.json`) executing live.
- **VO:**
  > "Agents can learn new rules, but never silently rewrite safety law. Toggle What-If mode, and unverified rules appear only as advisories—never overriding an official ban or permit requirement. Only a verified exception backed by an Evidence node takes effect, using the exact same Cypher query shared across Python and WASM."

---

### Beat 4 — Hard Benchmarks & Ground-Truth Eval (1:12 – 1:32)
- **Visual:**
  - Crisp, high-contrast benchmark card (using verified numbers from `docs/eval_report.md` and `README.md`):
    - **Regression Eval (`20/20`, 0.51s):** `100%` pass, `0%` false negatives vs. `53.33%` false negatives on Flat Keyword Baseline (`0/20` pass).
    - **Pre-Registered 60-Scenario Benchmark:** `60/60` (`100%`, Wilson 95% CI `[0.9398, 1.0]`, McNemar `p = 1.2e-07`).
    - **Live-LLM Subset (`12/12`):** `100%` accuracy & `100%` evidence traceability vs. `66.7%–91.7%` accuracy and `0%–33.3%` traceability across 9 blind runs (Gemini 4 Neon, Gemini 4 Hydrogen, ChatGPT).
    - **Pure-Python Oracle Cross-Check:** `10/10` scenarios matched.
- **VO:**
  > "Across 20 multi-leg regression cases, PackSafe hits 100% accuracy with zero missed hazards, compared to 53% missed by flat keyword lookup. On a pre-registered 60-scenario benchmark it scores 60 out of 60, and on live-LLM comparisons it delivers 100% evidence traceability where standalone frontier models drop as low as zero."

---

### Beat 5 — Single-File `.rl`, Three Runtimes & One-Command Repro (1:32 – 1:50)
- **Visual:**
  - Split screen:
    1. Terminal running `bash scripts/judge-demo.sh` (showing `relate-db`, MCP server, and `store/packsafe.rl` single-file graph with 6,035+ nodes / 640 items / 384-dim `item_vec` index).
    2. `SKILL.md` / MCP client snippet for Claude Code & Cursor.
  - Closing card:
    - **PackSafe** — *"Search proposes, relationships prove."*
    - Live WASM Workbench: `https://algieba-dean.github.io/PackSafe/`
    - Verify Locally: `bash scripts/judge-demo.sh`
    - Badges: `Single-File .rl` · `Python CLI + MCP + WASM` · `Zero Paid API Keys` · `MIT License`
- **VO:**
  > "One portable `.rl` file powers the Python CLI, local MCP server for Claude Code and Cursor, and the zero-install browser workbench—with zero paid API keys. Try it live in your browser or verify everything in one command with `bash scripts/judge-demo.sh`."

---

## Pre-Recording Checklist
- [ ] Record at `1920x1080` (60fps if possible), `125%–150%` browser/terminal zoom so all Cypher text and badges are readable on a laptop screen.
- [ ] Enable clean English captions/subtitles (YouTube `.vtt` or burned-in).
- [ ] Verify audio levels are crisp and there is no background music with copyright restrictions.
- [ ] Confirm `bash scripts/judge-demo.sh` runs cleanly right before recording so terminal output is 100% authentic.
