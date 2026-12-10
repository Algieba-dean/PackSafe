# FAA-Sourced Checkpoint Evaluation

The labels are author-derived from one FAA FAQ. They are not independently annotated, representative, or a blind holdout: the same source family was available during development, and product variants reuse a small set of answers.
Version 1 was committed before the first evaluation but omitted the lithium-ion chemistry assumption. Version 2 records that assumption after the first evaluation without changing the expected actions. Git timestamps alone do not establish wall-clock ordering; the source retrieval time is recorded separately.

FAA hazardous-material guidance at a hypothetical US departure checkpoint only. TSA, airline, foreign customs, travel advisories, and operating flights are not established. Allow means allowed by this FAA source under the stipulated facts, not clearance for the trip.

The 58 variants are 29 catalog items in two placements across five closely related battery groups, not 58 independent FAA questions. Vape Wh values are hypothetical case facts, not product specifications. All cases stipulate lithium-ion chemistry, personal use, an undamaged battery and short-circuit protection; checked laptops are also powered off and protected from activation. The current engine does not model all these facts.

Source: <https://www.faa.gov/hazmat/packsafe/airline-passengers-and-batteries> (retrieved 2026-12-10T07:29:25Z); retained snapshot SHA-256: `fa817217f92630b3fff8efb9765b1bf7cc9bf13b2edd0bbdaacc3ea72fa84f42`. Quote matching checks text containment, not legal interpretation or source authenticity.

Frozen label file SHA-256 (LF-normalized): `b7e71ee238b0ed47e281160555888507197c9bba3099c96693c1b11726c9f6ae`. Seed SHA-256: `e5814a86d6e27a9e64a4fdb093c4d45a3649d383851734d66ed5bb455934a7db`.

## Results

- Coverage: 21/58; abstentions: 37/58.
- Selective accuracy: 21/21 among decided cases.
- False allows: 0/36 among FAA labels requiring a ban or airline approval.
- False bans: 0 cases.
- Abstention reasons can overlap: `missing_airline_specific_policy` 6, `missing_primary_excerpt_rule` 37.

| Group | Cases | Decided | Correct Decided | False Allow | False Ban |
| --- | ---: | ---: | ---: | ---: | ---: |
| `spare_at_most_100wh` | 22 | 11 | 11/11 | 0 | 0 |
| `spare_101_to_160wh` | 12 | 6 | 6/6 | 0 | 0 |
| `spare_above_160wh` | 8 | 4 | 4/4 | 0 | 0 |
| `electronic_smoking_device` | 10 | 0 | N/A | 0 | 0 |
| `installed_laptop` | 6 | 0 | N/A | 0 | 0 |

## Case Results

The full source quote and missing-fact details for every variant are in [the machine-readable report](./faa_checkpoint_report.json).

| Case | FAA Label | PackSafe | Rule or Missing Reasons |
| --- | --- | --- | --- |
| `spare_at_most_100wh:power_bank_20000:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:power_bank_20000:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:power_bank_10000:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:power_bank_10000:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:power_bank_5000:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:power_bank_5000:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:power_bank_magsafe_37wh:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:power_bank_magsafe_37wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:power_bank_26800:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:power_bank_26800:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:pb_5000mah_magsafe:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:pb_5000mah_magsafe:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:pb_10000mah_pd:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:pb_10000mah_pd:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:pb_15000mah_travel:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:pb_15000mah_travel:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:pb_20000mah_65w:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:pb_20000mah_65w:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:pb_24000mah_140w:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:pb_24000mah_140w:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_at_most_100wh:pb_27000mah_99wh:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_at_most_100wh:pb_27000mah_99wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_101_to_160wh:power_bank_120wh:carry_on` | `airline_approval` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_101_to_160wh:power_bank_120wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_101_to_160wh:power_bank_140wh:carry_on` | `airline_approval` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_101_to_160wh:power_bank_140wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_101_to_160wh:pb_30000mah_111wh:carry_on` | `airline_approval` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_101_to_160wh:pb_30000mah_111wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_101_to_160wh:pb_32000mah_118wh:carry_on` | `airline_approval` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_101_to_160wh:pb_32000mah_118wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_101_to_160wh:pb_36000mah_133wh:carry_on` | `airline_approval` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_101_to_160wh:pb_36000mah_133wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_101_to_160wh:pb_40000mah_148wh:carry_on` | `airline_approval` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_101_to_160wh:pb_40000mah_148wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_above_160wh:power_bank_200wh:carry_on` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_above_160wh:power_bank_200wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_above_160wh:pb_50000mah_185wh:carry_on` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_above_160wh:pb_50000mah_185wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_above_160wh:pb_60000mah_222wh:carry_on` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_above_160wh:pb_60000mah_222wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `spare_above_160wh:pb_80000mah_296wh:carry_on` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `spare_above_160wh:pb_80000mah_296wh:checked` | `ban` | `ban` | us_faa_spare_lithium_checked |
| `electronic_smoking_device:vape_device:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_device:checked` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_pod_kit:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_pod_kit:checked` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_pod_system:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_pod_system:checked` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_disposable:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_disposable:checked` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_box_mod:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `electronic_smoking_device:vape_box_mod:checked` | `ban` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule |
| `installed_laptop:laptop_ultrabook_55wh:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule, missing_airline_specific_policy |
| `installed_laptop:laptop_ultrabook_55wh:checked` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule, missing_airline_specific_policy |
| `installed_laptop:laptop_macbook_70wh:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule, missing_airline_specific_policy |
| `installed_laptop:laptop_macbook_70wh:checked` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule, missing_airline_specific_policy |
| `installed_laptop:laptop_gaming_99wh:carry_on` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule, missing_airline_specific_policy |
| `installed_laptop:laptop_gaming_99wh:checked` | `allow` | `VERIFY_OFFICIAL_PORTAL` | missing_primary_excerpt_rule, missing_airline_specific_policy |

Reproduce: `python -m src.eval.faa_checkpoint_eval --write-report`. An abstention does not establish safety, and an FAA-only allow does not establish carrier approval.
