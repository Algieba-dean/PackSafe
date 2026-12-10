# Partial Audit of Historical Benchmark Labels

The 24-case suite is an author-designed regression set, not an independently
annotated benchmark. This is a partial review of six cases, not a validation of
all 24 labels. The remaining 18 are unreviewed here. The dataset's original
labels remain frozen for reproducibility; matching one does not prove a legal
conclusion. No review in this document establishes current travel clearance.

| Case | Finding | Consequence |
| --- | --- | --- |
| `rw_04` | The case names EU aviation security regulation 2015/1998 as a reference for a controlled-medicine customs decision, without citing the specific medicine-import rule that would require approval. | `pre_approval_required` remains unsubstantiated; the two-leg itinerary also needs jurisdiction-specific import facts and sources. |
| `rw_06` | GOV.UK says controlled drugs must be carried in hand luggage, but the case does not provide the medicine's formulation, classification, residency, prescription origin, or supporting documents. The `unit_value` of 120 is interpreted as supply days by the engine, not as proof of these facts. | The checked-bag `ban` is a match to the recorded label, not independent proof that this particular product is a controlled drug or that every separate obligation is resolved. |
| `rw_15` | The trip is JFK to CDG without a transit checkpoint. The cited EU screening guidance does not establish that CDG screens this arriving passenger's carry-on at departure from JFK. | The source-to-checkpoint attribution needs correction and a US departure-screening source; this does not by itself establish the final action. |
| `rw_21` | The trip departs LAX for YYZ without Canadian transit screening. CATSA guidance describes Canadian screening, not screening at LAX. | Do not count the CATSA citation as support for the US departure checkpoint; the correct US rule and its conditions require review. |
| `rw_22` | The [ABF medicines page](https://www.abf.gov.au/entering-and-leaving-australia/can-you-bring-it-in/categories/medicines-and-substances) says, in the `Medicine for personal use` entry, “You do not need a permit to bring in most prescription medicines even if they contain a controlled substance”. Its exemption is conditional and has exceptions. The case does not specify the formulation, personal-use purpose, prescription, supply duration or other relevant facts. | The page does not establish a blanket `pre_approval_required` for this case, nor does it establish that this specific medicine qualifies for exemption. Preserve the old label but do not treat it as validated; seek formulation-specific evidence and missing facts. |
| `rw_24` | The trip departs LHR for ZRH. The Swiss authority page cited by the case is not by itself evidence of the applicable UK departure-screening or airline checked-baggage requirements. | The source attribution and the full set of applicable checks need review before treating `allow` as ground truth. |

The ABF page loads its medicine entries dynamically. The retained
[`rw_22` excerpt](../data/evidence_cache/label_rw22_abf_20261210.json)
records the official endpoint and request, the retrieval timestamp and the
SHA-256 of the returned API response. Its checked quote is a contiguous prefix
of the sentence above; the complete sentence and exemption conditions remain
on the official page. The observation on 10 December 2026 does not establish
what was in force on the dataset's 7 December snapshot date. The excerpt check
establishes text containment only, not source authenticity or applicability.

These findings do not change the existing summary counts, expected actions or
historical model results. A future independently sourced benchmark should freeze
its facts and source-backed labels before running the systems being evaluated.
