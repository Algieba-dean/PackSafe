> **Working draft:** Verify the current results and browser deployment before recording. This is an illustrative demonstration, not travel clearance; see [README.md](../README.md) and [docs/JUDGES.md](./JUDGES.md).

# PackSafe — 1:50 Hackathon Demo Video Script

> **Target Duration:** `1:50` (strictly under the 2:00 cap, modeled after the highest-impact patterns from `#1 WaterChain`, `#4 Witness`, `#11 BlastRadius`, `#13 Crosswalk`, and `#16 Ripple`).  
> **Key Rules:** English-only narration, captions, and UI; real live footage (no mockups); `0` copyrighted music.

---

## Beat-by-Beat Storyboard & Voiceover

### Beat 1 — The Multi-Hop Hook (0:00 – 0:20)
- **Visual:**
  - Clean title card: **PackSafe — Offline Travel Compliance Graph for AI Agents** (`Built on Relate by Neo4j · Zero Paid API Keys`).
  - Show `PEK -> SIN (recheck_baggage: true) -> LHR` with a checked 77Wh spare drone battery.
  - Side-by-side callout:
    - *Route facts*: A baggage re-check creates an additional screening checkpoint.
    - *PackSafe + Relate Graph*: Shows the checkpoint, rule, evidence and unresolved checks separately.
- **Voiceover (VO):**
  > "A multi-leg trip can introduce extra checks. PackSafe models the itinerary, baggage and evidence as a graph, and tells you when it cannot establish a rule."

---

### Beat 2 — Live Relate WASM: Red Flag to Green Fix (0:20 – 0:48)
- **Visual:**
  - Screen recording of the live Browser Workbench (`https://algieba-dean.github.io/PackSafe/` or repo-root `python -m http.server`).
  - Show `PEK -> SIN -> LHR` and the additional Singapore checkpoint when re-check is enabled.
  - Preview **`Auto-Fix`**, explaining that Relate rolls back the candidate move, then confirm the move to carry-on.
  - Show the change from `ban` to `VERIFY_OFFICIAL_PORTAL`: other checks remain unresolved. Show the synthetic `SUB_UNIT_OF` split separately and label it synthetic.
- **VO:**
  > "At the Singapore re-check, the sourced carrier rule prohibits this checked spare battery. A transaction previews moving it to carry-on. The ban is removed, but remaining uncertainties still require official verification."

---

### Beat 3 — Safety Guardrails & Evidence Provenance (0:48 – 1:12)
- **Visual:**
  - Show an unverified rule as an advisory in the formal decision.
  - Explain that **`What-If (unverified)`** is hypothetical and may use unverified rules; it is not a formal decision.
  - Switch briefly to **`Cypher Console`** to show the shared parameterized Cypher query (`src/engine/queries.json`) executing live.
- **VO:**
  > "Unverified rules are leads, not formal evidence. What-if mode is a simulation. Source text, its applicability, and the trip date still need review."

---

### Beat 4 — Evaluation Limits (1:12 – 1:32)
- **Visual:**
  - Show the current author-designed 24-case regression: `3/24` exact matches and `21/24` verification stops.
  - Show the independent Python reference's `10/10` scenario agreement: nine are verification stops, not independently validated successes.
- **VO:**
  > "Coverage is limited: most of the current author-designed cases stop for verification. These labels are not an independent benchmark, and an abstention is not proof of safety."

---

### Beat 5 — Single-File `.rl`, Three Runtimes & One-Command Repro (1:32 – 1:50)
- **Visual:**
  - Split screen:
    1. Terminal running `bash scripts/judge-demo.sh`, showing the portable Relate store and verification results.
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
