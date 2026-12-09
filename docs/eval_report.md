# PackSafe Regression Evaluation

Historical report: generated before evidence quarantine; results and rule status
are not current. The original labels are retained for traceability.

```text
=== PackSafe Evaluation Report ===
Cases Passed       : 5/20 (25.0%)
False Negative Rate: 5/15 (33.3%)
False Positive Rate: 60.0% (3 false positives)
Source Traceability: 6/20 (30.0%)
Scope Matrix Match : 20/20 (100.0%)
Elapsed Time       : 2.307s
Day 2 Gate Status  : FAIL

--- Per-Case Breakdown ---
[FAIL] CASE-01: Carry-on liquid bottle over 100ml (139.5ms)
       - Action mismatch for item='120ml liquid' bag_type='carry_on': expected 'ban', got 'VERIFY_OFFICIAL_PORTAL'
       - Reason for item='120ml liquid' missing keyword '100' (got 'No primary-source rule covers liquid_aerosol_gel in carry_on at Leg 1 PEK (origin_security, security_airside).')
       - Expected sources ['IATA'] not all present in observed sources []
[FAIL] CASE-02: Carry-on liquids aggregate over 1000ml (20.7ms)
       - Action mismatch for item='travel liquid' bag_type='carry_on': expected 'ban', got 'VERIFY_OFFICIAL_PORTAL'
       - Reason for item='travel liquid' missing keyword '1000' (got 'No primary-source rule covers liquid_aerosol_gel in carry_on at Leg 1 PEK (origin_security, security_airside).')
       - Expected sources ['IATA'] not all present in observed sources []
       - Expected aggregation violation with agg_scope='per_leg_bag' not found (observed: [])
[PASS] CASE-03: Lithium battery <=100Wh falls back to IATA allow (21.5ms)
[PASS] CASE-04: Lithium battery 100-160Wh requires airline approval (35.6ms)
[FAIL] CASE-05: Lithium battery over 160Wh is banned (1088.6ms)
       - Expected sources ['IATA'] not all present in observed sources ['SG']
[FAIL] CASE-06: Controlled prescription medication entering SG (26.5ms)
       - Action mismatch for item='prescription painkiller' bag_type='checked': expected 'pre_approval_required', got 'VERIFY_OFFICIAL_PORTAL'
       - Expected sources ['SG'] not all present in observed sources []
[FAIL] CASE-07: Transit airside with recheck_baggage=false (58.0ms)
       - Expected sources ['IATA', 'UK'] not all present in observed sources ['SG', 'UK']
[FAIL] CASE-08: Transit airside with recheck_baggage=true (26.7ms)
       - Action mismatch for item='120ml liquid' bag_type='checked': expected 'allow', got 'VERIFY_OFFICIAL_PORTAL'
       - Expected sources ['IATA'] not all present in observed sources ['SG']
[FAIL] CASE-09: Transit landside triggers customs_landside for both bags (46.6ms)
       - Expected sources ['IATA', 'SG'] not all present in observed sources ['SG', 'UK']
[PASS] CASE-10: Unknown item resolves to VERIFY_OFFICIAL_PORTAL (24.5ms)
[PASS] CASE-11: Split-Pack detaches drone battery to carry-on without ghost double-count (58.2ms)
[PASS] CASE-12: Split-Pack on one of two identical drones leaves second battery banned in checked (46.7ms)
[FAIL] CASE-13: Split-Pack move relocates 120ml liquid from carry-on to checked (43.2ms)
       - Action mismatch for item='120ml liquid' bag_type='checked': expected 'allow', got 'VERIFY_OFFICIAL_PORTAL'
       - Expected sources ['IATA'] not all present in observed sources []
       - Overall action mismatch: expected 'allow', got 'VERIFY_OFFICIAL_PORTAL'
[FAIL] CASE-14: Unverified rule (verify=false) surfaces ADVISORY without overriding ban (138.7ms)
       - Action mismatch for item='120ml liquid' bag_type='carry_on': expected 'ban', got 'VERIFY_OFFICIAL_PORTAL'
       - Reason for item='120ml liquid' missing keyword '100' (got 'No primary-source rule covers liquid_aerosol_gel in carry_on at Leg 1 PEK (origin_security, security_airside).')
       - Expected sources ['IATA'] not all present in observed sources []
[FAIL] CASE-15: Unverified rule (verify=false) does not override pre_approval_required (43.5ms)
       - Action mismatch for item='prescription painkiller' bag_type='checked': expected 'pre_approval_required', got 'VERIFY_OFFICIAL_PORTAL'
       - Expected sources ['SG'] not all present in observed sources []
[FAIL] CASE-16: Verified exception rule (verify=true) overrides baseline and traces to Evidence (38.7ms)
       - Action mismatch for item='prescription painkiller' bag_type='checked': expected 'allow', got 'VERIFY_OFFICIAL_PORTAL'
       - Expected sources ['agent_learned'] not all present in observed sources []
       - Expected at least one decision with attached Evidence node, but none found
       - Overall action mismatch: expected 'allow', got 'VERIFY_OFFICIAL_PORTAL'
[FAIL] CASE-17: Dual-domain conflict selects strictest Airline rule over Country/IATA allow (31.7ms)
       - Action mismatch for item='vape' bag_type='carry_on': expected 'ban', got 'VERIFY_OFFICIAL_PORTAL'
       - Expected sources ['agent_learned'] not all present in observed sources []
       - Overall action mismatch: expected 'ban', got 'VERIFY_OFFICIAL_PORTAL'
[FAIL] CASE-18: Airline overrides 100-160Wh while 80Wh falls back to IATA 0-100Wh (38.9ms)
       - Expected sources ['IATA', 'SG'] not all present in observed sources ['SG']
[FAIL] CASE-19: Session reset clears transient nodes while preserving agent_learned + Evidence (89.8ms)
       - Action mismatch for item='vape' bag_type='carry_on': expected 'ban', got 'VERIFY_OFFICIAL_PORTAL'
       - Expected sources ['agent_learned'] not all present in observed sources []
       - Expected at least one decision with attached Evidence node, but none found
[FAIL] CASE-20: 4-leg mixed transit with EU Bloc 3-hop (FRA -> DE -> EU) and per_trip aggregation (112.3ms)
       - Action mismatch for item='prescription painkiller' bag_type='checked': expected 'pre_approval_required', got 'VERIFY_OFFICIAL_PORTAL'
```
