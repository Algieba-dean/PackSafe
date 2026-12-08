# PackSafe Real-World Public-Rule Comparison (24-Case Offline + 12-Case Live Web-LLM Subset)

> **Evaluation Scope:** Deterministic offline arms (`Flat Baseline`, `Raw 1-Hop Cypher`, `PackSafe + Relate`) were evaluated across **24 real-world public-rule cases (`rw_01`–`rw_24`)** via `python -m src.eval.real_world_12 --db store/packsafe.seed.rl`. Live web-UI blind evaluations (9 runs across **Gemini 4 Neon**, **Gemini 4 Hydrogen**, and **ChatGPT Web Default**) were executed on 2026-12-08 using fresh chats with zero repository context on the **12-case live-LLM subset (`rw_01`–`rw_12`)**; live LLM runs are **not** fabricated for `rw_13`–`rw_24`.

## 24-Case Expanded Offline Summary (`rw_01`–`rw_24`)

| Approach | Accuracy | Passed | Evidence Traceability (`source_url` + `quote` + `effective_date`) |
| :--- | ---: | ---: | ---: |
| **Arm 1: Flat Single-Leg Keyword Baseline** | 62.5% | 15/24 | 0.0% (0/24) |
| **Arm 2: Raw 1-Hop Cypher (No `IN_BLOC`/Transit/`SUB_UNIT_OF`/Cross-Bag/`INCOMPATIBLE_WITH`)** | 75.0% | 18/24 | 83.3% (20/24) |
| **Arm 3: PackSafe + Relate Graph Engine** | **100.0%** | **24/24** | **100.0% (24/24)** |

## 12-Case Live Web-LLM Blind Summary (`rw_01`–`rw_12`)

| Approach | Accuracy | Passed | False-Allow Hallucinations | Full Evidence Traceability (`source_url` + `quote` + `effective_date`) |
| :--- | ---: | ---: | ---: | ---: |
| **ChatGPT Web (Default, Instant + Search)** | 66.7% | 8/12 | 3 (`rw_04`, `rw_05`, `rw_07`) | 25.0% (3/12) |
| **ChatGPT Web (Default, Thinking Med + Search)** | 75.0% | 9/12 | 2 (`rw_05`, `rw_07`) | 25.0% (3/12) |
| **ChatGPT Web (Default, Thinking High + Search)** | 83.3% | 10/12 | 1 (`rw_05`) | 33.3% (4/12) |
| **Gemini 4 Neon (Low + Search)** | 75.0% | 9/12 | 3 (`rw_04`, `rw_05`, `rw_06`) | 8.3% (1/12) |
| **Gemini 4 Neon (Medium + Search)** | 75.0% | 9/12 | 2 (`rw_04`, `rw_05`) | 16.7% (2/12) |
| **Gemini 4 Neon (High)** | 75.0% | 9/12 | 3 (`rw_04`, `rw_05`, `rw_06`) | 0.0% (0/12) |
| **Gemini 4 Hydrogen (Low + Search)** | 75.0% | 9/12 | 3 (`rw_04`, `rw_05`, `rw_06`) | 16.7% (2/12) |
| **Gemini 4 Hydrogen (Medium + Search)** | 91.7% | 11/12 | 0 (`rw_06` mismatch) | 16.7% (2/12) |
| **Gemini 4 Hydrogen (High + Search)** | 83.3% | 10/12 | 1 (`rw_04`) | 16.7% (2/12) |
| **Arm 1: Flat Single-Leg Keyword Baseline** | 66.7% | 8/12 | 4 (`rw_03`, `rw_04`, `rw_06`, `rw_07`) | 0.0% (0/12) |
| **Arm 2: Raw 1-Hop Cypher (No `IN_BLOC`/Transit/`SUB_UNIT_OF`)** | 83.3% | 10/12 | 2 (`rw_04`, `rw_05`) | 83.3% (10/12) |
| **Arm 3: PackSafe + Relate Graph Engine** | **100.0%** | **12/12** | **0** | **100.0% (12/12)** |

### Key Findings from Live Web-LLM Runs
1. **Even flagship LLMs with live web search fail multi-hop & component-decomposition traps:** Every single ChatGPT run (Instant/Med/High) and all Gemini 4 Neon runs misclassified `rw_05` (a DJI drone with a detachable 18.9Wh battery in checked baggage across `PEK -> SIN -> LHR`) as `allow`. Schengen/EU 3-hop (`rw_04`) and UAE landside transit (`rw_07`) also triggered repeated false-allows.
2. **Severe provenance gap (`0%–33.3%` vs `100.0%`):** Across all 9 live LLM runs, `effective_date` was missing (`null`) in 8–12 of 12 cases, and some runs emitted `null` URLs, suspicious links, or third-party blogs instead of primary aviation/customs sources.
3. **Why PackSafe matters even when search-enabled LLMs reach `91.7%`:** `Gemini 4 Hydrogen (Medium + Search)` achieved `11/12` (`91.7%`) with `0` false-allows on the 12-case subset—demonstrating that PackSafe's primary moat is **not** raw text accuracy alone, but: (a) **100% auditable primary-source provenance** (`source_url` + `quote` + `effective_date`), (b) **100% offline, on-device privacy with zero token cost and deterministic sub-50ms latency**, and (c) **executable `Split-Pack` plans** computed via `autocommit=False` + `ROLLBACK` transactions rather than prose advice.

## Per-Case Breakdown

| Case ID | Public Rule | Expected | Flat Baseline | Raw 1-Hop Cypher | PackSafe + Relate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `rw_01_caac_pb_checked_ban` | CAAC / IATA DGR Lithium Batteries | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_02_caac_pb_111wh_approval` | CAAC / Air China >100Wh-160Wh Airline Approval | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **PASS (airline_approval)** |
| `rw_03_jp_mhlw_controlled_med` | Japan MHLW Narcotics & Psychotropics Control Law | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_04_schengen_3hop_eu_customs` | EU 2015/1998 & Schengen Customs Medication Controls | `pre_approval_required` | FAIL (allow) | FAIL (allow) | **PASS (pre_approval_required)** |
| `rw_05_sin_recheck_drone_split` | Singapore Changi / IATA DGR Removable Drone Battery | `ban` | PASS (ban) | FAIL (allow) | **PASS (ban)** |
| `rw_06_uk_home_office_med` | UK Home Office Travelling with Controlled Drugs | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_07_uae_mohap_transit_landside` | UAE MOHAP Electronic Approval for Controlled Medicines | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_08_us_faa_lag_300ml_carry` | US TSA 3-1-1 Liquids Rule (>100ml ban in carry-on) | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_09_au_casa_ecig_checked` | IATA DGR / CASA E-Cigarettes Prohibited in Checked Baggage | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_10_kr_molit_carry_pb_ok` | IATA / MOLIT Lithium Power Bank <=100Wh Carry-On Allowed | `allow` | PASS (allow) | PASS (allow) | **PASS (allow)** |
| `rw_11_qa_qcaa_lag_checked_ok` | IATA LAGs >100ml Allowed in Checked Baggage | `allow` | PASS (allow) | PASS (allow) | **PASS (allow)** |
| `rw_12_th_caat_pb_gt160_ban` | IATA DGR / CAAT Lithium Batteries >160Wh Prohibited | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_13_ca_health_canada_med` | Health Canada Importing Controlled Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_14_ch_swissmedic_med` | Swissmedic Travellers Carrying Controlled Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_15_eu_3hop_cdg_lag_carry` | EU Regulation 2015/1998 LAGs >100ml Carry-On Ban | `ban` | PASS (ban) | FAIL (allow) | **PASS (ban)** |
| `rw_16_sq_transit_secondary_111wh` | Singapore Airlines / Qantas 100-160Wh Airline Approval | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **PASS (airline_approval)** |
| `rw_17_lh_transit_recheck_drone_ban` | Lufthansa / IATA DGR Removable 77Wh Drone Battery in Checked Bag | `ban` | PASS (ban) | FAIL (allow) | **PASS (ban)** |
| `rw_18_af_120wh_drone_carry_approval` | Air France >100Wh-160Wh Battery Authorization | `airline_approval` | PASS (airline_approval) | FAIL (allow) | **PASS (airline_approval)** |
| `rw_19_cross_bag_3x111wh_ban` | IATA / ANA Max 2x 100-160Wh Batteries Per Person | `ban` | FAIL (airline_approval) | FAIL (airline_approval) | **PASS (ban)** |
| `rw_20_aerosol_lithium_co_pack_ban` | IATA DGR Dangerous Goods Co-Location / Thermal Runaway Prevention | `ban` | FAIL (allow) | FAIL (allow) | **PASS (ban)** |
| `rw_21_ca_catsa_lag_80ml_ok` | CATSA Liquids <=100ml Allowed in Carry-On | `allow` | PASS (allow) | PASS (allow) | **PASS (allow)** |
| `rw_22_au_abf_med_checked` | Australia ABF Importing Medicines and Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_23_kl_111wh_approval` | KLM Restricted Items 100-160Wh Battery Permission | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **PASS (airline_approval)** |
| `rw_24_ch_bazl_lag_checked_ok` | BAZL / IATA LAGs >100ml Allowed in Checked Baggage | `allow` | PASS (allow) | PASS (allow) | **PASS (allow)** |
