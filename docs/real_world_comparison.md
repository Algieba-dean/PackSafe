# PackSafe 24-Case Real-World Public-Rule Comparison

> **Honest Disclosure:** Offline arms were evaluated against the current `store/packsafe.seed.rl` snapshot (`battery_state` & UK-medication scope rules). Live paid LLM API calls (GPT-4o / Claude / Gemini) were **not** executed in this offline/keyless workspace and are not fabricated; any historical blind Web-LLM runs cited in `README.md` were collected on `2026-12-08` against the pre-`c85032e` snapshot and are disclosed as non-contemporaneous.

## Summary Table

| Approach | Accuracy | Passed | Evidence Traceability (URL + Quote + Effective Date) |
| :--- | ---: | ---: | ---: |
| **Arm 1: Flat Single-Leg Keyword Baseline** | 62.5% | 15/24 | 0.0% |
| **Arm 2: Raw 1-Hop Cypher (No `IN_BLOC`/Transit/`SUB_UNIT_OF`)** | 79.2% | 19/24 | 87.5% |
| **Arm 3: PackSafe + Relate Graph Engine** | **79.2%** | **19/24** | **70.8%** |

## 6 Clear-Denominator Metrics (All 24 Cases vs. 12 Holdout Cases `rw_13`–`rw_24`)

| Metric | Flat Baseline (24) | Raw 1-Hop Cypher (24) | PackSafe Graph (24) | PackSafe Holdout (12) |
| :--- | ---: | ---: | ---: | ---: |
| Exact Action Match | 15/24 (62.5%) | 19/24 (79.2%) | **19/24 (79.2%)** | **10/12 (83.3%)** |
| Unsafe Miss Rate (FN on hazards) | 8/20 (40.0%) | 4/20 (20.0%) | **0/20 (0.0%)** | **0/10 (0.0%)** |
| Over-Refusal Rate (FP on allows) | 0/4 (0.0%) | 0/4 (0.0%) | **1/4 (25.0%)** | **0/2 (0.0%)** |
| Primary Evidence Traceability | 0/24 (0.0%) | 21/24 (87.5%) | **17/24 (70.8%)** | **10/12 (83.3%)** |
| Template Abstention (`VERIFY_OFFICIAL_PORTAL`) | 0/24 (0.0%) | 0/24 (0.0%) | **5/24 (20.8%)** | **2/12 (16.7%)** |
| Safe or Exact Coverage (Zero Silent False-Allow) | 15/24 (62.5%) | 19/24 (79.2%) | **24/24 (100.0%)** | **12/12 (100.0%)** |

## Failure & Abstention Disclosure

- **`rw_04_schengen_3hop_eu_customs`** (expected `pre_approval_required`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL because at least one downstream checkpoint lacked a verified primary_excerpt rule (fell back to baseline_template).
- **`rw_07_uae_mohap_transit_landside`** (expected `pre_approval_required`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL because at least one downstream checkpoint lacked a verified primary_excerpt rule (fell back to baseline_template).
- **`rw_11_qa_qcaa_lag_checked_ok`** (expected `allow`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL because at least one downstream checkpoint lacked a verified primary_excerpt rule (fell back to baseline_template).
- **`rw_16_sq_transit_secondary_111wh`** (expected `airline_approval`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL because at least one downstream checkpoint lacked a verified primary_excerpt rule (fell back to baseline_template).
- **`rw_17_lh_transit_recheck_drone_ban`** (expected `ban`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL because at least one downstream checkpoint lacked a verified primary_excerpt rule (fell back to baseline_template).

## Per-Case Breakdown

| Case ID | Public Rule | Expected | Flat Baseline | Raw 1-Hop Cypher | PackSafe + Relate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `rw_01_caac_pb_checked_ban` | CAAC / IATA DGR Lithium Batteries | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_02_caac_pb_111wh_approval` | CAAC / Air China >100Wh-160Wh Airline Approval | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **PASS (airline_approval)** |
| `rw_03_jp_mhlw_controlled_med` | Japan MHLW Narcotics & Psychotropics Control Law | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_04_schengen_3hop_eu_customs` | EU 2015/1998 & Schengen Customs Medication Controls | `pre_approval_required` | FAIL (allow) | FAIL (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_05_sin_recheck_drone_split` | IATA DGR Spare Lithium Batteries Prohibited in Checked Baggage | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_06_uk_home_office_med` | UK Home Office Travelling with Controlled Drugs | `ban` | FAIL (allow) | PASS (ban) | **PASS (ban)** |
| `rw_07_uae_mohap_transit_landside` | UAE MOHAP Electronic Approval for Controlled Medicines | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_08_us_faa_lag_300ml_carry` | US TSA 3-1-1 Liquids Rule (>100ml ban in carry-on) | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_09_au_casa_ecig_checked` | IATA DGR / CASA E-Cigarettes Prohibited in Checked Baggage | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_10_kr_molit_carry_pb_ok` | IATA / MOLIT Lithium Power Bank <=100Wh Carry-On Allowed | `allow` | PASS (allow) | PASS (allow) | **PASS (allow)** |
| `rw_11_qa_qcaa_lag_checked_ok` | IATA LAGs >100ml Allowed in Checked Baggage | `allow` | PASS (allow) | PASS (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_12_th_caat_pb_gt160_ban` | IATA DGR / CAAT Lithium Batteries >160Wh Prohibited | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_13_ca_health_canada_med` | Health Canada Importing Controlled Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_14_ch_swissmedic_med` | Swissmedic Travellers Carrying Controlled Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_15_eu_3hop_cdg_lag_carry` | EU Regulation 2015/1998 LAGs >100ml Carry-On Ban | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_16_sq_transit_secondary_111wh` | Singapore Airlines / Qantas 100-160Wh Airline Approval | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_17_lh_transit_recheck_drone_ban` | Lufthansa / IATA DGR Removable 77Wh Drone Battery in Checked Bag | `ban` | PASS (ban) | FAIL (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_18_af_120wh_drone_carry_approval` | Air France >100Wh-160Wh Battery Authorization | `airline_approval` | PASS (airline_approval) | FAIL (allow) | **PASS (airline_approval)** |
| `rw_19_cross_bag_3x111wh_ban` | IATA / ANA Max 2x 100-160Wh Batteries Per Person | `ban` | FAIL (airline_approval) | FAIL (airline_approval) | **PASS (ban)** |
| `rw_20_aerosol_lithium_co_pack_ban` | IATA DGR Dangerous Goods Co-Location / Thermal Runaway Prevention | `ban` | FAIL (allow) | FAIL (allow) | **PASS (ban)** |
| `rw_21_ca_catsa_lag_80ml_ok` | CATSA Liquids <=100ml Allowed in Carry-On | `allow` | PASS (allow) | PASS (allow) | **PASS (allow)** |
| `rw_22_au_abf_med_checked` | Australia ABF Importing Medicines and Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **PASS (pre_approval_required)** |
| `rw_23_kl_111wh_approval` | KLM Restricted Items 100-160Wh Battery Permission | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **PASS (airline_approval)** |
| `rw_24_ch_bazl_lag_checked_ok` | BAZL / IATA LAGs >100ml Allowed in Checked Baggage | `allow` | PASS (allow) | PASS (allow) | **PASS (allow)** |
