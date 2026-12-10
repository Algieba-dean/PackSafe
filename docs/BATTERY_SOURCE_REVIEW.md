# Battery Source Review

Initial official-page review on 2026-12-10. An HTTP success alone does not
prove the policy is readable, current, or applicable. Failed requests are
observations from this environment, not claims that an airline lacks a policy.

| Airline | Official source checked | Observation and scope |
|---|---|---|
| Cathay Pacific (CX) | [Lithium batteries](https://www.cathaypacific.com/cx/en_US/baggage/controlled-and-banned-items/lithium-batteries.html) | Readable; spare batteries prohibited in checked baggage. One spare-lithium rule added; effective date unknown. |
| American Airlines (AA) | [Restricted items](https://www.aa.com/web/i18n/travel-info/baggage/restricted-items.html) | Readable; portable chargers prohibited in checked baggage and each limited to 100 Wh. Two narrow power-bank rules added; effective date unknown. The section also states a two-charger limit; no general battery allowance is inferred from it. |
| Singapore Airlines (SQ) | [Baggage restrictions](https://www.singaporeair.com/en_UK/sg/travel-info/baggage/baggage-restrictions/) | Readable; previously reviewed SQ-specific battery rules remain in the store. |
| Qantas (QF) | [Dangerous goods](https://www.qantas.com/en-au/baggage/dangerous-goods) | Readable; previously reviewed checked power-bank ban and 2027-01-01 over-100-Wh ban remain in the store. No pre-2027 allowance is inferred. |
| Air New Zealand (NZ) | [Batteries and devices](https://www.airnewzealand.com/en-nz/travel-info/baggage/travelling-with-batteries-devices) | Readable; spare power banks must be in carry-on baggage and are limited to 100 Wh each. Two narrow rules added; effective date unknown. The source also states a two-power-bank limit; no broad allowance is inferred. |
| British Airways (BA) | [Restricted items](https://www.britishairways.com/content/information/baggage-essentials/restricted-items) | Returned a JavaScript shell without readable battery policy. No rule promoted. |
| Lufthansa (LH) | [Dangerous goods](https://www.lufthansa.com/us/en/dangerous-goods) | HTTP 403 in this environment. No rule promoted. |
| Japan Airlines (JL) | [Restricted baggage](https://www.jal.co.jp/jp/en/inter/baggage/limit/) | HTTP 403 in this environment. No rule promoted. |
| Korean Air (KE) | [Restricted items](https://www.koreanair.com/contents/plan-your-travel/baggage/restricted-items) | HTTP 403 in this environment. No rule promoted. |
| Emirates (EK) | [Dangerous goods](https://www.emirates.com/english/before-you-fly/baggage/dangerous-goods-policy/) | Request did not complete in this environment. No rule promoted. |
| KLM (KL) | [Restricted items](https://www.klm.com/information/baggage/restricted-items-hand-baggage) | Request did not complete in this environment. No rule promoted. |
| Air France (AF) | [Prohibited and regulated items](https://wwws.airfrance.us/information/bagages/produits-interdits-et-reglementes) | Request did not complete in this environment. No rule promoted. |
| United Airlines (UA) | [Dangerous items](https://www.united.com/en/us/fly/baggage/dangerous-items.html) | Request did not complete in this environment. An FAA page alone does not prove United's policy. |
| All Nippon Airways (NH) | [Candidate dangerous-goods page](https://www.ana.co.jp/en/jp/guide/prepare/baggage/hazardous/) | The candidate URL returned 404. Locate and review a current official page before promotion. |
| Delta Air Lines (DL) | [Electronics restrictions](https://www.delta.com/us/en/baggage/prohibited-or-restricted-items/personal-care-medical-electronics) | The returned page did not expose the battery policy as readable text. No rule promoted. |
| Air China (CA), China Eastern (MU) | Existing candidate links point to CAAC rather than carrier policy | State guidance is not proof of a particular airline's adoption. Review official carrier sources separately. |

The new source snapshots are stored as compressed original HTML under
`data/evidence_cache/source_{cx,aa,nz}_20261210.html.gz`. SHA-256 values refer to
the uncompressed HTTP response bytes; automated checks verify the snapshots and
the quotations. Source matching does not establish legal validity or make the
policies transferable to other carriers.
