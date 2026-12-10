# PackSafe Key Evidence Human Review Log

> **Open evidence issue (10 December 2026):** The historical generic liquid rules below do not model airport-specific limits or exemptions. The UK government's [liquids guidance](https://www.gov.uk/hand-luggage-restrictions/liquids) says restrictions vary by airport and identifies exemptions; the cited generic IATA LAG URL could not be verified during this review. All 61 historical liquid rules are now `verified: false` with `candidate_submission` provenance. Their effective dates are `Unknown`, and their text is retained as a policy summary, not an exact quotation. Both engines suppress unverified liquid aggregation bans and return `VERIFY_OFFICIAL_PORTAL` except for the explicitly scoped Heathrow, TSA and CATSA cases below. Historical table entries are retained for audit, not confirmation of current applicability.

**Heathrow scoped policy:** [Heathrow's hand-baggage guidance](https://www.heathrow.com/at-the-airport/security-and-baggage/hand-baggage-and-liquids) states that containers up to 2 L can pass its security. Its [assistance guide](https://www.heathrow.com/at-the-airport/assistance-and-accessibility/assistance-departure-guide) conflicts on Terminal 4. The graph therefore promotes only `lhr_t235_shampoo_carry_2l`, scoped to terminals 2, 3 and 5, an explicitly declared ordinary nonhazardous shampoo, a nonmetal/noninsulated container, and a known container capacity above zero and at most 2,000 ml. This is an airport security-screening decision, not a finding about every other aviation or customs rule. Effective date is unknown; historical trips before the 2026-12-10 source check abstain. Terminal 4, missing facts, other items and larger containers abstain. Source fields and applicability assumptions are visible in the decision.

**Other review leads, not promoted rules:** Heathrow's [medical guidance](https://www.heathrow.com/at-the-airport/security-and-baggage/medical-equipment-and-medication) describes an exemption for essential liquid medicines over 100 ml. Changi's [passenger guidance](https://nowboarding.changiairport.com/travel-the-world/tips-on-carry-on-liquids-and-security-screening.html) lists medical and infant-related exceptions. [CAAS's packing guide](https://www.caas.gov.sg/resources/safety-tips-for-air-travel/pack-for-your-flight/) uses both “100 mL or more” and “more than 100 ml” in separate passages, so the exact boundary needs clarification. These sources were checked on 2026-12-10; they do not establish that all conditions have been modeled.

**Power-bank coverage boundary:** The [IATA operator guidance for the 27 March 2026 ICAO addendum](https://www.iata.org/contentassets/90f8038b0eea42069554b2f4530f49ea/guidance-to-operators---power-banks.pdf) describes a two-power-bank limit and notes that adoption and enforceability vary by state. A previously reproduced `PEK -> LHR` trip on CA with three 74 Wh power banks in carry-on returned `allow` under the generic 20-spare-battery tier. Both engines now count identified power banks across carry-on bags and require verification above two on or after 27 March 2026 (or when the travel date is unknown), unless an independently established ban already applies. Carrier/state adoption and mixed-capacity aggregate enforcement still require further evidence review; this fallback is not a universal ban.

The Singapore counterfactual uses an illustrative codeine prescription: HSA's [personal medication guide](https://file.go.gov.sg/document-guide-for-bringing-in-personal-medications.pdf) lists codeine in Appendix A (23 October 2026). The traveler, route, dose and UK schedule are scenario inputs, not facts established by that listing. An omitted or unrecognized Singapore substance classification must be verified; the engine does not infer a transit exemption from an unknown classification. Check the original HSA guide for the exact formulation and current policy.

> **Important:** `audit-rules` checks graph fields and freshness, while `src.cli verify` also validates retained excerpt caches against source records. These checks do **not** prove the authenticity of a retained snapshot, statutory accuracy, legal applicability, or current validity. A `primary_excerpt` quote must match its retained excerpt; unreviewed candidates have no `quote` and their `policy_summary` is not a quotation. The historical table below is not a list of currently authoritative rules.

Decision evidence exposes the retrieval timestamp, snapshot SHA-256 and date
basis. The workbench labels the result as a match against retained text rather
than a source-authenticity or legal-validity guarantee.

**TSA review, 2026-12-10:** The retained TSA excerpt directs travelers to pack
containers larger than 3.4 ounces or 100 milliliters in checked baggage. The
formal rule is deliberately narrower: it applies only to the catalog's ordinary,
non-hazardous shampoo group when the traveler supplies its profile, container type
and capacity. The catalog classifies three ordinary shampoo items in this group;
medicinal and aerosol products are not inferred to belong to it.
It does not determine whether checked carriage is permitted, or cover medications,
infant nourishment, duty-free liquids, or other exemptions. An unknown effective
date is not treated as proof that the current page applied historically.

**CATSA review, 2026-12-10:** [CATSA's screening page](https://www.catsa-acsta.gc.ca/en/what-can-bring/liquids-non-solid-food-personal-items)
states that carry-on containers must be 100 ml/100 g or less and lists
exemptions, including medicines and infant-related items. The new rule applies
only to a confirmed ordinary nonhazardous shampoo in the catalog group, with
explicit container type and capacity above 100 ml, at a Canadian security
checkpoint. It does not grant permission for containers at or below the
boundary, where the one-litre bag and other requirements remain unmodeled.
The checked snapshot does not prove earlier applicability.

**SQ quantity source, 2026-12-10:** The current [Singapore Airlines baggage
page](https://www.singaporeair.com/en_UK/sg/travel-info/baggage/baggage-restrictions/)
explicitly states the two-power-bank limit. Its effective date is unknown; the
model applies the rule no earlier than the source check. The older advisory
URL in the historical table below returned 404 during this review. Do not
infer the current quantity limit applied on 2026-04-15 from that table.

**IATA e-cigarette review, 2026-12-10:** IATA's passenger guidance states that
electronic smoking devices containing batteries must be in carry-on baggage.
The checked-baggage rule requires an installed battery and does not establish
whether a destination permits importing the device. An e-liquid bottle was
reclassified as liquid, not a battery-powered e-cigarette. A retrieval date is
not treated as an effective date.

For a manual source review, save the official page as a UTF-8 HTML or text snapshot and run
`python -m src.ingest.verify_evidence --evidence-id <id> --snapshot <file> --html`
(omit `--html` for plain text). The command checks whether the recorded `exact_quote`
appears in the supplied snapshot and prints its SHA-256. It does not establish the snapshot's
origin, the applicability of the rule, or its current validity; the reviewer must verify those
separately. It never promotes a candidate rule.

**Evidence quarantine, 2026-12-10:** The table below records historical interpretations,
not current rule status. Rules without matched source text are now unverified candidates
and cannot govern formal decisions. Inspect the current rule files or run
`python -m src.ingest.verify_evidence --cache --strict` for current excerpt status.
Retained excerpts and snapshot hashes support reproducibility but do not independently
establish source authenticity, the legal applicability of an interpretation, or currency.

**Airline listing quarantine:** The inherited entries for Abacus International
(`1B`), 1Time Airline (`1T`) and Blue Air (`0B`) are retained only under
`quarantined_airline_listings` in `data/rules/topology.json`; they are not
selectable or routable airline nodes. This is not an assertion about current
code ownership. The remaining topology listings have not all been independently
reviewed and are not proof of an operating carrier or its IATA membership.

**IATA applicability quarantine:** The `FOLLOWS_BASELINE` links are inherited
topology assumptions, not evidence that each carrier adopted a particular
IATA provision. The 67th-edition table itself says state or operator
variations may limit its provisions and tells passengers to check their airline.
The five previously formal IATA lithium and vaping rules are now unverified
rules: their matched excerpts remain available as leads, but neither they nor
their quantity limits govern a formal decision without carrier-specific or
applicable state evidence. For example, an otherwise uncovered 74 Wh spare
carried on JL now requires verification instead of receiving a generic `allow`.
The Python and browser decision paths also treat every inherited airline
baseline as an advisory, even when its rule is marked verified. A formal
airline rule must be attached directly to the airline and backed by evidence
that actually supports that airline's policy; geography rules use their own
airport, country and bloc paths. Browser what-if mode can explore unverified
rules but is not a formal decision.
Rebuilding a graph does not fetch sources: `RuleTier.fetched_at` now copies a
recorded evidence retrieval time, or stays empty when none is recorded.

**Singapore Airlines spare batteries:** The current Singapore Airlines baggage
page separately states that spare lithium batteries are not allowed in checked
baggage. The new SQ-specific rule uses that matched excerpt, requires a known
spare or detached battery, and leaves installed devices and local restrictions
to separate checks. Its effective date is unknown; historical travel before the
2026-12-10 source check requires verification.

**Qantas power banks:** The observed dangerous-goods page prohibits power banks
in checked baggage and announces a prohibition on power banks above 100Wh
effective 2027-01-01. The checked-baggage notice has no stated start date;
earlier travel remains unverified. The future restriction applies only when the
trip date establishes it is in force; without a date, a not-yet-effective rule
cannot decide the case or produce a quantity violation. These Qantas-specific
rules do not establish policies for other carriers or non-power-bank batteries.

**Catalog battery states:** Direct lithium-battery catalog entries now state
whether the modeled item is a spare battery or a device with an installed
battery. Ingestion no longer treats the entire lithium category as spare: a
new item without a state remains unknown and does not match a spare-only rule.
The catalog classification describes the modeled item, not proof of a
traveler's actual packing; explicit traveler-provided state can override it.

**Cathay Pacific and American Airlines:** Cathay's published policy prohibits
spare batteries in checked baggage. American's portable-charger section says
power banks are not allowed in checked baggage and must not exceed 100 Wh.
The American excerpt preserves the order of its heading, column labels and
list items; it is not a single sentence. The rules are limited respectively to
spare lithium batteries and spare power banks; neither establishes permission
for installed devices, other battery types, or other airlines. The pages did
not establish an effective date, so trips before the 2026-12-10 source check
require verification. Full compressed source snapshots and their hashes are
retained alongside the matching excerpt records.

**Air New Zealand power banks:** The airline's battery guidance limits power
banks to 100 Wh each and directs batteries to cabin baggage with protected
terminals. Two rules cover spare power banks in checked baggage and those
above 100 Wh in carry-on baggage. Installed devices and other batteries are
outside these rules. The page does not state when the policy began, so trips
before the 2026-12-10 source check require verification.

**Airline applicability:** For batteries and electronic smoking devices at
airside checkpoints, a geographic permission or conditional approval alone
does not prove the operating airline permits the item. In that situation the
engine requests airline-policy verification; a separately established ban
still applies. This guard does not establish completeness of every jurisdiction's
policy or of the remaining categories.

**Review finding, 2026-12-10:** The GOV.UK medicine page's prior 3-month and Schedule 1
quotations were paraphrases. Four UK evidence records now contain text matched against the
page, SHA-256 `47aa70d695edc5b9dc6bde7d40fc679253a824c204210aceb7a1d568878ebc13`
(the hash is of the retrieved HTML, not a retained snapshot). Their publication and legal
effective dates are not established by that match, so the recorded effective date is unknown.
The table below is a historical interpretation log; its earlier quoted wording is not evidence
of verbatim text. Applicability and date attribution still require legal review.

**FAA review, 2026-12-10:** The checked-baggage spare lithium rule uses the
FAA PackSafe page's verbatim sentence about carrying spare batteries in the cabin.
Retrieved HTML SHA-256: `8cb9f44e8d30b7c67a5304cd513650dab17cb2680de4e4e6ec64e1253b94e982`
(the snapshot is not retained). The page distinguishes installed batteries and
states it was last updated on August 11, 2026; that is not a legal effective
date, which remains unknown.

**IATA review, 2026-12-10:** Four spare-battery rules link to retained excerpts
from the 67th-edition Table 2.3.A PDF. The extracted text contains table columns
interleaved with row text, so the quoted fragments must be read with their row
context and the original table. PDF SHA-256:
`4ce1da6e7eb17816acbb89cee4911c59b63f5e30c3ff6e035dcc4c6f07f910d4`.

**Singapore HSA review, 2026-12-10:** Six controlled-medication rules cite three
matched excerpts about approval, airside transit, and prohibited medication.
The observed page SHA-256 is
`39f823d4e333ebf9bd5925feae5f7c80022396575343c7fc3be9b83afe653562`.
The effective dates remain unknown and classification and itinerary facts still
need to be established separately.

**Singapore Airlines review, 2026-12-10:** Two power-bank rules cite an
excerpt cached from the airline's 15 April 2026 advisory. The advisory URL
later returned 404; the cached text reports the effective date, watt-hour
tiers and baggage placement, but the page is no longer independently
recheckable at that address. Previously observed page SHA-256:
`a156fc16742942522b7f0a71143905abcc06ba60649487abff4aa50fd90fde36`.

| Rule ID & Jurisdiction | Originating Agency & Link | Source Excerpt / Policy Summary | PackSafe Interpretation (`notes`) | Scope (Country/Airline, Item, Placement, Leg/Checkpoint) | Effective Date Basis & `last_checked_at` | Abstention Fallback | Test / Demo Mapping |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `iata_li_checked_0_100` (`IATA`) | International Air Transport Association (IATA) DGR ([iata.org](https://www.iata.org/en/programs/cargo/dgr/lithium-batteries/)) | Policy summary (IATA DGR 2.3.5.9 / Lithium Batteries Passenger Guidance): *"Spare/loose lithium batteries, including power banks, are forbidden in checked baggage."* | Applies strictly to `spare` / `detached` lithium-ion batteries (`0–100Wh`) in `checked` baggage; does **not** apply to `installed` batteries inside devices. | All IATA baseline airlines · `lithium_battery` (`battery_state='spare'`, `0–100Wh`) · `checked` · `security_airside` | `effective_date: 2026-01-01` (IATA DGR 67th Ed.) · `last_checked_at: 2026-12-10` | Installed batteries in checked devices with no installed-PED rule fall back to `VERIFY_OFFICIAL_PORTAL`. | Main demo `PEK->SIN->LHR`, `judge_experiment` Steps 1–4, `ib_01`–`ib_07`, `rw_01`, `rw_05`, `CASE-08`, `CASE-11`, `ho_01`–`ho_02` |
| `iata_lag_carry_gt_100` (`IATA`) | Historical generic IATA link could not be verified | Unverified legacy summary; no exact quotation asserted. | Candidate only; airport policy and exemptions need verification. | Liquid carry-on; jurisdiction applicability unproven. | `effective_date: Unknown`; `verified: false`; `candidate_submission`. | `VERIFY_OFFICIAL_PORTAL`; no aggregation ban. | Historical demo and regression cases; expected labels may now differ. |
| `sg_med_carry` / `sg_med_checked` (`SG`) | Singapore HSA ([personal medications](https://www.hsa.gov.sg/travelling-with-medication-and-medical-devices/personal-medications/)) | Policy summary: importing medication containing substances on the HSA controlled list requires approval. | Applies to confirmed entry of controlled medication, subject to the source's exclusions and limitations. | `SG` · `controlled_medication` · `carry_on` / `checked` · `customs_landside` | `effective_date: Unknown`; last checked `2026-12-09`. | Unknown classification or entry status requires verification; transit and prohibited medication have separate rules. | `judge_experiment` Steps 3–5, `CASE-06`, `CASE-09`, `ho_06` |
| `uk_med_carry_le_90d` (`UK`) | UK Home Office / GOV.UK ([gov.uk](https://www.gov.uk/take-medicine-in-or-out-uk)) | Verbatim: *"If you’re not a UK resident, you will need to carry a letter of proof that the medicine was prescribed for you."* The page separately discusses the three-month supply limit. | PackSafe requires known `drug_schedule` (`schedule_2`–`4`), `residency_status`, and `<88` days (or explicit `supply_start_date`/`supply_end_date` `< 3` calendar months); UK residents with `foreign_prescriber` must contact DFLU (`VERIFY_OFFICIAL_PORTAL`). | `UK` (`LHR`/`LGW`/`MAN`) · `controlled_medication` · `carry_on` · `customs_landside` | `effective_date: Unknown` · `last_checked_at: 2026-12-10` | Missing/invalid enums, `88–92` day boundary without dates, `>=3` months, or UK resident foreign Rx fall back to `VERIFY_OFFICIAL_PORTAL`. | Main demo `PEK->SIN->LHR`, `judge_experiment` Steps 1–4, `test_uk_controlled_med_four_cases_and_placements`, `ho_01`–`ho_02` |
| `uk_med_checked_hand_luggage_only` (`UK`) | UK Home Office / GOV.UK ([gov.uk](https://www.gov.uk/take-medicine-in-or-out-uk)) | Verbatim: *"You must carry medicine containing a controlled drug with you in your hand luggage when entering or leaving the UK."* | Emits `ban` on `checked` placement **and** preserves a separate `::supply_obligation` decision for documentation/licence/verification. | `UK` (`LHR`/`LGW`/`MAN`) · `controlled_medication` · `checked` · `customs_landside` | `effective_date: Unknown` · `last_checked_at: 2026-12-10` | Separate supply check independently falls back to `VERIFY_OFFICIAL_PORTAL` when facts are missing/boundary. | `rw_06`, `CASE-07`, `CASE-09`, `test_uk_controlled_med_four_cases_and_placements` |
| `uk_med_carry_schedule_1` (`UK`) | UK Home Office DFLU ([gov.uk](https://www.gov.uk/take-medicine-in-or-out-uk)) | Verbatim: *"You cannot bring schedule 1 drugs into the UK without a licence."* | Dedicated rule for `drug_schedule='schedule_1'` (`pre_approval_required`), preserving any coexisting missing/invalid facts as a separate `VERIFY_OFFICIAL_PORTAL` item. | `UK` (`LHR`/`LGW`/`MAN`) · `controlled_medication` (`drug_schedule='schedule_1'`) · `carry_on` (and `::supply_obligation` for `checked`) · `customs_landside` | `effective_date: Unknown` · `last_checked_at: 2026-12-10` | Coexisting missing/invalid `residency_status` or `supply_days` remains surfaced alongside Schedule 1 DFLU licence requirement. | `test_uk_schedule_1_dedicated_rule_and_coexisting_missing_facts` (Python, MCP, WASM) |
| `sq_li_carry_100_160` (`SQ`) | Singapore Airlines ([baggage restrictions](https://www.singaporeair.com/en_UK/ca/travel-info/baggage/baggage-restrictions/)) | Policy summary: spare lithium batteries over 100 Wh and up to 160 Wh require prior airline approval and are limited to two in carry-on. | Applies to `spare` / `detached` batteries in cabin baggage on SQ-operated legs. | `SQ` · `lithium_battery` · `carry_on` · `security_airside` | `effective_date: Unknown`; last checked `2026-12-09`. | Historical applicability must be verified; installed batteries require separate evidence. | `ho_03`, `rw_16`, `CASE-04` |
| `eu_lag_carry_gt_100` (`EU`) | European Commission ([transport.ec.europa.eu](https://transport.ec.europa.eu/transport-modes/air/aviation-security_en)) | Legacy summary pending evidence review, including airport and exemption scope. | Liquid rule is a non-binding candidate. | EU bloc liquid carry-on. | `effective_date: Unknown`; `verified: false`; `candidate_submission`. | `VERIFY_OFFICIAL_PORTAL`. | Historical `rw_04`, `rw_15`, `CASE-20` expectations may differ. |
| `sg_med_transit_airside_carry` / `sg_med_transit_airside_checked` (`SG`) | Singapore HSA ([hsa.gov.sg](https://www.hsa.gov.sg/travelling-with-medication-and-medical-devices/personal-medications/)) | Policy summary (HSA Personal Medication Portal): *"Travellers transiting through Singapore airside without clearing immigration do not require prior HSA approval for personal medications (prohibited substances remain banned)."* | Separates `traveler_enters_country` from `medication_enters_country` and `recheck_baggage`: airside transit or traveler-only entry while medication remains airside does not trigger `sg_med_carry`; missing `medication_enters_country` when rechecking or entering forces `VERIFY_OFFICIAL_PORTAL`. | `SG` (`SIN`) · `controlled_medication` (`substance_class != 'prohibited'`) · `carry_on` / `checked` · `security_airside` | `effective_date: Unknown` (undated on HSA portal) · `last_checked_at: 2026-12-09` | Unknown `substance_class` or `medication_enters_country` returns `VERIFY_OFFICIAL_PORTAL`. | `test_sg_hsa_transit_counterfactual_suite` |
| `sg_med_prohibited_carry` / `sg_med_prohibited_checked` (`SG`) | Singapore HSA ([hsa.gov.sg](https://www.hsa.gov.sg/travelling-with-medication-and-medical-devices/personal-medications/)) | Policy summary (HSA Personal Medication Portal): *"Prohibited substances such as cannabis and cannabis extracts are strictly not allowed in Singapore, including during airside transit."* | Blocks `substance_class='prohibited'` across **all** scopes (`scope='all'`), overriding any airside transit exemption. | `SG` (`SIN`) · `controlled_medication` (`substance_class='prohibited'`) · `carry_on` / `checked` · `all` | `effective_date: Unknown` (undated on HSA portal) · `last_checked_at: 2026-12-09` | None (strict `ban`). | `test_sg_hsa_transit_counterfactual_suite` |
| `sq_pb_checked_ban` / `sq_pb_carry_gt_160` (`SQ`) | Singapore Airlines advisory ([historical URL, now 404](https://www.singaporeair.com/en_UK/ch/corporate/newsroom/newsalert-listing/advisory-on-the-carriage-of-power-banks-on-board-sia-flights-/)) | Cached excerpt: `>160Wh` is prohibited and power banks cannot be checked. | These power-bank tiers use the cached advisory's 15 April 2026 date. | `SQ` · `lithium_battery` (`item_subtype='power_bank'`) · `checked` / `carry_on` · `security_airside` | Cached advisory: `2026-04-15`; source URL was unavailable on review. | Missing Wh capacity returns `VERIFY_OFFICIAL_PORTAL`; earlier travel requires separate evidence. | `test_sq_power_bank_2026_counterfactual_suite` |
| `sq_pb_carry_0_100` (`SQ`) | Singapore Airlines ([current baggage restrictions](https://www.singaporeair.com/en_UK/sg/travel-info/baggage/baggage-restrictions/)) | The page permits power banks up to 100Wh without prior approval and limits passengers to two power banks. | Two-bank cross-bag cap within this tier, not general spare camera/laptop batteries. Mixed power-bank tiers may still require verification. | `SQ` · `lithium_battery` (`item_subtype='power_bank'`) · `carry_on` · `security_airside` | Effective date unknown; used no earlier than the 2026-12-10 source check. | Earlier dates require verification; missing Wh capacity requires verification. | `test_route_comparison_is_rolled_back_and_cites_real_rule_path` |
| `sq_pb_carry_100_160` (`SQ`) | Singapore Airlines ([current baggage restrictions](https://www.singaporeair.com/en_UK/sg/travel-info/baggage/baggage-restrictions/)) | The `100–160Wh` row requires prior approval for power banks and spare batteries and limits spares to two pieces per passenger. | A power bank in this tier triggers a count of **all** spare/detached lithium batteries in the same tier across carry-on bags; lower-capacity or installed batteries do not count. | `SQ` · `lithium_battery` (`item_subtype='power_bank'`) · `carry_on` · `security_airside` | Effective date unknown; used no earlier than the 2026-12-10 source check. | Earlier dates fall back to other applicable evidence or verification. | `test_sq_power_bank_2026_counterfactual_suite` |
| `rw_20` (`synthetic_regression`) | Synthetic co-pack regression (not a full official route proof) | *"No unbacked official ban on co-packing 80ml personal-care aerosol + 74Wh power bank in carry-on."* | Scoped as `synthetic_regression` in `data/real_world_cases.json` to verify PackSafe does not fabricate an unbacked aerosol + battery `INCOMPATIBLE_WITH` ban. | `synthetic_regression` · `liquid_aerosol_gel` (`80ml`) + `lithium_battery` (`74Wh`) · `carry_on` | `effective_date: N/A (synthetic regression)` · `last_checked_at: 2026-12-09` | Unbacked `INCOMPATIBLE_WITH` edges remain non-blocking advisories. | `rw_20_personal_aerosol_and_pb_carryon_ok` |
| `CMB` / `LK` (`Sri Lanka`, no captured customs rule) | Sri Lanka Customs | No primary-source excerpt ingested for Sri Lanka controlled medication import. | PackSafe stops with `VERIFY_OFFICIAL_PORTAL` rather than fabricating a customs clearance or ban. | `LK` (`CMB`) · `controlled_medication` · `carry_on` / `checked` · `customs_landside` | No rule captured. | Strict `VERIFY_OFFICIAL_PORTAL` abstention. | `ib_32`, `judge_experiment` Step 5 |

---

## Incident-Inspired Scenario Reference (Not a Legal Rule)

- **Case ID / UI Preset:** `[Incident-Inspired] May 2026 Checked Power Bank (HRG -> LTN)`
- **Confirmed Public News Facts (BBC / AP, May 2026):** An easyJet flight (`EZY2618`, Hurghada, Egypt to London Luton) diverted precautionarily to Rome Fiumicino after a passenger reported a power bank charging a device inside checked luggage in the aircraft hold.
- **Recorded incident facts:** The flight took place on `2026-05-19`; its reported checked power bank's capacity is unknown. The graph uses a generic power bank with no capacity rather than assuming a specific model. The traveler's identity and interaction with PackSafe are illustrative.
- **Operator and regulator review:** [Plane Finder's flight history](https://planefinder.net/data/flight/U22618/history/5-34869704) lists the flight on 19 May 2026 with registration G-UZEH; [an incident report](https://www.airportia.com/news/easyjet-a20n-near-rome-on-may-19th-2026-charging-power-bank-in-cargo-hold/) also identifies G-UZEH. [easyJet's terms](https://www.easyjet.com/en/terms-and-conditions?webview=true) say flights identified by EZY are normally operated by easyJet UK Limited; this is evidence of the likely operator, not independent proof of this flight's actual operating certificate. The [UK CAA](https://www.caa.co.uk/commercial-industry/airlines/dangerous-goods/changes-to-rules-on-the-carriage-of-lithium-cellsbatteries-and-power-banks/) states that amended passenger power-bank rules effective 27 March 2026 require carry-on placement. The reported flight designator and the airline group terms suggest, but do not independently establish, the operating entity on that specific date. The present graph does not separately model the flight's legal operating entity or establish the regulator's specific applicability to this flight; neither the EZY designator nor the shared U2 code alone is sufficient to apply the rule to every easyJet-branded flight. These links are review context, not a binding graph decision.
- **CAA aircraft register cross-check (retrieved 2026-12-10):** The [G-INFO aircraft details](https://ginfoapi.caa.co.uk/api/aircraft/details/73527) identify G-UZEH as registered from 9 April 2025, with EASYJET AIRLINE COMPANY LTD as registered owner and EASYJET UK LTD as the *current* AOC holder. [G-INFO search help](https://www.caa.co.uk/aircraft-register/g-info/search-g-info/) explicitly says the AOC-holder field does not show former holders. Registration ownership is not proof of the AOC holder on the incident date. A historical operating-certificate assignment or flight-specific operator record is still needed before promoting the rule to an unconditional flight-specific decision.
- **Historical outcome and limit:** The graph returns `ban` for checked power banks under `u2_checked_power_bank_snapshot_20260511`, including when capacity is unknown. Its source is an [11 May 2026 archived easyJet check-in page](https://web.archive.org/web/20260511075841/https://www.easyjet.com/en/checkin/dangerousgoods), which lists spare lithium batteries under forbidden hold luggage and mentions power banks in footnote 6. The retained snapshot and exact excerpt are hash-checked. Applying that observation to 19 May assumes the policy remained unchanged; the actual policy start date is unknown, and the snapshot does not itself prove continuity. The [ICAO addendum](https://www.icao.int/sites/default/files/publications/DocSeries/9284_2025_2026_add_01_en.pdf) and UK CAA guidance are additional context, not a separate modeled regulatory decision. News reports are incident evidence, not statutory rules. The model does not evaluate in-flight charging or predict diversions.
