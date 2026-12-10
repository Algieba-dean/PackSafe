# PackSafe 24-Case Internal Mixed Regression Comparison

> **Scope:** Author-designed cases include a synthetic regression. These cases are not an independent holdout. The keyword baseline uses its own rules; the graph arms have different access to the store, so this is not a controlled same-evidence comparison. Historical live-LLM results used an earlier snapshot and are not head-to-head results for this version.

A [partial label audit](./LABEL_AUDIT.md) identifies unsubstantiated expectations and source-to-checkpoint mismatches. Labels and counts remain unchanged.

## Summary Table

| Approach | Exact action match | Passed | Evidence fields present (arm-specific; see below) |
| :--- | ---: | ---: | ---: |
| **Arm 1: Flat Single-Leg Keyword Baseline** | 66.7% | 16/24 | 0.0% |
| **Arm 2: Raw 1-Hop Cypher (No `IN_BLOC`/Transit/`SUB_UNIT_OF`)** | 79.2% | 19/24 | 87.5% |
| **Arm 3: PackSafe + Relate Graph Engine** | **12.5%** | **3/24** | **12.5%** |

Evidence metrics are not comparable: raw Cypher counts a URL on any returned rule, while PackSafe counts cases with nonempty URL, quote and date fields on every returned decision. A field may contain `Unknown` or a policy summary. Neither metric checks that a source is correct, applicable, or an exact quotation.
The raw 1-hop arm also ignores rule provenance, source dates, scoped liquid facts and checkpoint applicability. For example, it incorrectly applies the Canadian screening rule to `rw_21`, which departs from the US. Treat it as a deliberately limited baseline, not a same-evidence control.

## Metrics (all 24 cases vs. 12-case adversarial subset `rw_13`–`rw_24`)

| Metric | Flat Baseline (24) | Raw 1-Hop Cypher (24) | PackSafe Graph (24) | PackSafe Subset (12) |
| :--- | ---: | ---: | ---: | ---: |
| Exact Action Match | 16/24 (66.7%) | 19/24 (79.2%) | **3/24 (12.5%)** | **1/12 (8.3%)** |
| Unsafe Miss Rate (FN on hazards) | 7/19 (36.8%) | 3/19 (15.8%) | **0/19 (0.0%)** | **0/9 (0.0%)** |
| Over-Refusal Rate (FP on allows) | 0/5 (0.0%) | 1/5 (20.0%) | **5/5 (100.0%)** | **3/3 (100.0%)** |
| Evidence fields present (arm-specific) | 0/24 (0.0%) | 21/24 (87.5%) | **3/24 (12.5%)** | **1/12 (8.3%)** |
| Abstention (`VERIFY_OFFICIAL_PORTAL`) | 0/24 (0.0%) | 0/24 (0.0%) | **21/24 (87.5%)** | **11/12 (91.7%)** |
| Exact match or abstention | 16/24 (66.7%) | 19/24 (79.2%) | **24/24 (100.0%)** | **12/12 (100.0%)** |

## Failure & Abstention Disclosure

- **`rw_01_caac_pb_checked_ban`** (expected `ban`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_02_caac_pb_111wh_approval`** (expected `airline_approval`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_03_jp_mhlw_controlled_med`** (expected `pre_approval_required`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_04_schengen_3hop_eu_customs`** (expected `pre_approval_required`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_07_uae_mohap_transit_landside`** (expected `pre_approval_required`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_08_us_faa_lag_300ml_carry`** (expected `ban`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_09_au_casa_ecig_checked`** (expected `ban`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_10_kr_molit_carry_pb_ok`** (expected `allow`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_11_qa_qcaa_lag_checked_ok`** (expected `allow`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_12_th_caat_pb_gt160_ban`** (expected `ban`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_13_ca_health_canada_med`** (expected `pre_approval_required`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_14_ch_swissmedic_med`** (expected `pre_approval_required`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_15_eu_3hop_cdg_lag_carry`** (expected `ban`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_17_lh_transit_recheck_drone_ban`** (expected `ban`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_18_af_120wh_drone_carry_approval`** (expected `airline_approval`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_19_cross_bag_3x111wh_ban`** (expected `ban`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_20_personal_aerosol_and_pb_carryon_ok`** (expected `allow`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_21_ca_catsa_lag_80ml_ok`** (expected `allow`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_22_au_abf_med_checked`** (expected `pre_approval_required`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_23_kl_111wh_approval`** (expected `airline_approval`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.
- **`rw_24_ch_bazl_lag_checked_ok`** (expected `allow`, actual `VERIFY_OFFICIAL_PORTAL`): Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence for the specific checkpoint.

## Per-Case Breakdown

| Case ID | Public Rule | Expected | Flat Baseline | Raw 1-Hop Cypher | PackSafe + Relate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `rw_01_caac_pb_checked_ban` | CAAC / IATA DGR Lithium Batteries | `ban` | PASS (ban) | PASS (ban) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_02_caac_pb_111wh_approval` | CAAC / Air China >100Wh-160Wh Airline Approval | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_03_jp_mhlw_controlled_med` | Japan MHLW Narcotics & Psychotropics Control Law | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_04_schengen_3hop_eu_customs` | EU 2015/1998 & Schengen Customs Medication Controls | `pre_approval_required` | FAIL (allow) | FAIL (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_05_sin_recheck_drone_split` | IATA DGR Spare Lithium Batteries Prohibited in Checked Baggage | `ban` | PASS (ban) | PASS (ban) | **PASS (ban)** |
| `rw_06_uk_home_office_med` | UK Home Office Travelling with Controlled Drugs | `ban` | FAIL (allow) | PASS (ban) | **PASS (ban)** |
| `rw_07_uae_mohap_transit_landside` | UAE MOHAP Electronic Approval for Controlled Medicines | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_08_us_faa_lag_300ml_carry` | US TSA 3-1-1 Liquids Rule (>100ml ban in carry-on) | `ban` | PASS (ban) | PASS (ban) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_09_au_casa_ecig_checked` | IATA DGR / CASA E-Cigarettes Prohibited in Checked Baggage | `ban` | PASS (ban) | PASS (ban) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_10_kr_molit_carry_pb_ok` | IATA / MOLIT Lithium Power Bank <=100Wh Carry-On Allowed | `allow` | PASS (allow) | PASS (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_11_qa_qcaa_lag_checked_ok` | IATA LAGs >100ml Allowed in Checked Baggage | `allow` | PASS (allow) | PASS (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_12_th_caat_pb_gt160_ban` | IATA DGR / CAAT Lithium Batteries >160Wh Prohibited | `ban` | PASS (ban) | PASS (ban) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_13_ca_health_canada_med` | Health Canada Importing Controlled Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_14_ch_swissmedic_med` | Swissmedic Travellers Carrying Controlled Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_15_eu_3hop_cdg_lag_carry` | EU Regulation 2015/1998 LAGs >100ml Carry-On Ban | `ban` | PASS (ban) | PASS (ban) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_16_sq_transit_secondary_111wh` | Singapore Airlines / Qantas 100-160Wh Airline Approval | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **PASS (airline_approval)** |
| `rw_17_lh_transit_recheck_drone_ban` | Lufthansa / IATA DGR Removable 77Wh Drone Battery in Checked Bag | `ban` | PASS (ban) | FAIL (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_18_af_120wh_drone_carry_approval` | Air France >100Wh-160Wh Battery Authorization | `airline_approval` | PASS (airline_approval) | FAIL (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_19_cross_bag_3x111wh_ban` | IATA / ANA Max 2x 100-160Wh Batteries Per Person | `ban` | FAIL (airline_approval) | FAIL (airline_approval) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_20_personal_aerosol_and_pb_carryon_ok` | Synthetic co-pack regression: verifies no unbacked official ban on co-packing 80ml aerosol + 74Wh power bank (SQ power bank policy: singaporeair.com) | `allow` | PASS (allow) | PASS (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_21_ca_catsa_lag_80ml_ok` | CATSA Liquids <=100ml Allowed in Carry-On | `allow` | PASS (allow) | FAIL (ban) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_22_au_abf_med_checked` | Australia ABF Importing Medicines and Substances | `pre_approval_required` | FAIL (allow) | PASS (pre_approval_required) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_23_kl_111wh_approval` | KLM Restricted Items 100-160Wh Battery Permission | `airline_approval` | PASS (airline_approval) | PASS (airline_approval) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
| `rw_24_ch_bazl_lag_checked_ok` | BAZL / IATA LAGs >100ml Allowed in Checked Baggage | `allow` | PASS (allow) | PASS (allow) | **FAIL (VERIFY_OFFICIAL_PORTAL)** |
