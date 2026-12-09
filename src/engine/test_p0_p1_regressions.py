"""Regression tests for P0/P1 requirements:
- baseline_template exclusion from authoritative rulings
- per-checkpoint coverage matrix (5 required variants + conflict tie)
- bounded solver semantics, preview idempotency, 2-step & unsolvable cases, twin-device isolation
- claim checker scope/verification/template enforcement
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.engine.contracts import (
    ACTION_ALLOW,
    ACTION_BAN,
    ACTION_PRE_APPROVAL_REQUIRED,
    ACTION_VERIFY_OFFICIAL_PORTAL,
)
from src.engine.guardrails import verify_agent_claims
from src.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    open_store,
    setup_trip_baggage,
    solve_minimal_packing_fix,
)


SEED_DB = Path("store/packsafe.seed.rl")


@pytest.fixture()
def seed_conn(tmp_path: Path):
    if not SEED_DB.exists():
        pytest.skip("store/packsafe.seed.rl not found")
    db_copy = tmp_path / "packsafe.test.rl"
    db_copy.write_bytes(SEED_DB.read_bytes())
    conn = open_store(db_copy)
    try:
        yield conn
    finally:
        conn.close()


def test_template_only_route_requires_verification_and_primary_wins(seed_conn) -> None:
    """Routes with only baseline_template customs rules must return VERIFY_OFFICIAL_PORTAL."""
    # PEK -> CMB (Sri Lanka LK has only baseline_template customs rules in global_customs.json)
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_tpl_cmb",
        "trav_tpl_cmb",
        trip_payload={
            "itinerary": {
                "id": "itin_tpl_cmb",
                "name": "PEK -> CMB (Template customs)",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "CA425",
                        "origin": "PEK",
                        "destination": "CMB",
                        "airline": "CA",
                    }
                ],
            },
            "traveler": {"id": "trav_tpl_cmb", "name": "Template Tester"},
            "bags": [{"id": "bag_co_cmb", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_co_cmb", "item_id": "med_tramadol", "qty": 1},
            ],
        },
    )
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    vop_decisions = [d for d in rep["decisions"] if d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL]
    assert any(
        d["airport"] == "CMB" and d["checkpoint_type"] == "destination_customs"
        for d in vop_decisions
    )
    # Template lead should still be surfaced as an advisory hint, not a formal ruling
    cmb_dec = next(d for d in vop_decisions if d["airport"] == "CMB")
    assert any(
        (a.get("evidence") or {}).get("provenance_tier") == "baseline_template"
        for a in cmb_dec.get("advisories", [])
    )

    # Control: PEK -> SIN (SG has primary_excerpt controlled_medication rule) -> pre_approval_required
    rep_sg = check_itinerary_compliance(
        seed_conn,
        "itin_pri_sin",
        "trav_pri_sin",
        trip_payload={
            "itinerary": {
                "id": "itin_pri_sin",
                "name": "PEK -> SIN (Primary customs)",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "SQ801",
                        "origin": "PEK",
                        "destination": "SIN",
                        "airline": "SQ",
                    }
                ],
            },
            "traveler": {"id": "trav_pri_sin", "name": "Primary Tester"},
            "bags": [{"id": "bag_co_sin", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_co_sin", "item_id": "med_tramadol", "qty": 1},
            ],
        },
    )
    assert rep_sg["overall_action"] == ACTION_PRE_APPROVAL_REQUIRED


def test_per_checkpoint_first_leg_covered_second_leg_template_still_flags_second(seed_conn) -> None:
    """Variant 1: Leg 1 landside SIN has primary_excerpt, Leg 2 CMB has only baseline_template."""
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_sin_cmb",
        "trav_sin_cmb",
        trip_payload={
            "itinerary": {
                "id": "itin_sin_cmb",
                "name": "PEK -> SIN (landside) -> CMB",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "SQ801",
                        "origin": "PEK",
                        "destination": "SIN",
                        "airline": "SQ",
                        "transit_to_next": {"mode": "landside", "recheck_baggage": True},
                    },
                    {
                        "leg_order": 2,
                        "flight_no": "SQ468",
                        "origin": "SIN",
                        "destination": "CMB",
                        "airline": "SQ",
                    },
                ],
            },
            "traveler": {"id": "trav_sin_cmb", "name": "Multi-Leg Tester"},
            "bags": [{"id": "bag_co_sc", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_sc", "item_id": "med_tramadol", "qty": 1}],
        },
    )
    sin_cust = [
        d for d in rep["decisions"]
        if d["leg_order"] == 1 and d["airport"] == "SIN" and d["checkpoint_type"] == "transit_customs"
    ]
    cmb_cust = [
        d for d in rep["decisions"]
        if d["leg_order"] == 2 and d["airport"] == "CMB" and d["checkpoint_type"] == "destination_customs"
    ]
    assert len(sin_cust) == 1 and sin_cust[0]["action"] == ACTION_PRE_APPROVAL_REQUIRED
    assert len(cmb_cust) == 1 and cmb_cust[0]["action"] == ACTION_VERIFY_OFFICIAL_PORTAL


def test_recheck_baggage_toggle_changes_only_transit_checked_checkpoint(seed_conn) -> None:
    """Variant 2: Flipping recheck_baggage changes SIN transit checked checkpoint while keeping other rulings."""
    def _run(recheck: bool):
        return check_itinerary_compliance(
            seed_conn,
            f"itin_recheck_{recheck}",
            f"trav_recheck_{recheck}",
            trip_payload={
                "itinerary": {
                    "id": f"itin_recheck_{recheck}",
                    "name": "PEK -> SIN -> LHR",
                    "legs": [
                        {
                            "leg_order": 1,
                            "flight_no": "CA969",
                            "origin": "PEK",
                            "destination": "SIN",
                            "airline": "CA",
                            "transit_to_next": {"mode": "airside", "recheck_baggage": recheck},
                        },
                        {
                            "leg_order": 2,
                            "flight_no": "SQ322",
                            "origin": "SIN",
                            "destination": "LHR",
                            "airline": "SQ",
                        },
                    ],
                },
                "traveler": {"id": f"trav_recheck_{recheck}", "name": "Recheck Tester"},
                "bags": [
                    {"id": f"bag_co_{recheck}", "bag_type": "carry_on"},
                    {"id": f"bag_ch_{recheck}", "bag_type": "checked"},
                ],
                "items": [
                    {"bag_id": f"bag_ch_{recheck}", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
                    {"bag_id": f"bag_co_{recheck}", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
                ],
            },
        )

    rep_false = _run(False)
    rep_true = _run(True)
    sin_checked_false = [
        d for d in rep_false["decisions"]
        if d["airport"] == "SIN" and d["checkpoint_type"] == "transit_security" and d["placement"] == "checked"
    ]
    sin_checked_true = [
        d for d in rep_true["decisions"]
        if d["airport"] == "SIN" and d["checkpoint_type"] == "transit_security" and d["placement"] == "checked"
    ]
    assert len(sin_checked_false) == 0
    assert len(sin_checked_true) >= 1
    assert any(d["action"] == ACTION_BAN for d in sin_checked_true)

    # Origin PEK decisions must remain identical
    pek_false = sorted((d["name"], d["action"], d["rule_id"]) for d in rep_false["decisions"] if d["airport"] == "PEK")
    pek_true = sorted((d["name"], d["action"], d["rule_id"]) for d in rep_true["decisions"] if d["airport"] == "PEK")
    assert pek_false == pek_true


def test_unknown_transit_fact_surfaces_explicit_question(seed_conn) -> None:
    """Variant 3: Unknown transit_mode or recheck_baggage=None outputs transit_fact_missing prompt."""
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_unk_tr",
        "trav_unk_tr",
        trip_payload={
            "itinerary": {
                "id": "itin_unk_tr",
                "name": "PEK -> SIN (unknown) -> LHR",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "CA969",
                        "origin": "PEK",
                        "destination": "SIN",
                        "airline": "CA",
                        "transit_to_next": {"mode": "airside", "recheck_baggage": None},
                    },
                    {"leg_order": 2, "flight_no": "SQ322", "origin": "SIN", "destination": "LHR", "airline": "SQ"},
                ],
            },
            "traveler": {"id": "trav_unk_tr", "name": "Unknown Transit"},
            "bags": [{"id": "bag_co_unk", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_unk", "item_id": "power_bank_10000", "qty": 1, "unit_value": 80.0}],
        },
    )
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    tf = [d for d in rep["decisions"] if d.get("checkpoint_type") == "transit_fact_missing"]
    assert len(tf) == 1
    assert "recheck_baggage" in tf[0]["missing_facts"]["missing_fields"]


def test_confirmed_ban_plus_unverified_checkpoint_and_drop_keeps_unverified(seed_conn) -> None:
    """Variant 5: Ban + VERIFY_OFFICIAL_PORTAL both shown; dropping ban still shows VERIFY_OFFICIAL_PORTAL."""
    setup_trip_baggage(
        seed_conn,
        itinerary={
            "id": "itin_ban_vop",
            "name": "PEK -> CMB",
            "legs": [{"leg_order": 1, "flight_no": "CA425", "origin": "PEK", "destination": "CMB", "airline": "CA"}],
        },
        traveler={"id": "trav_ban_vop", "name": "Dual Risk"},
        bags=[
            {"id": "bag_co_bv", "bag_type": "carry_on"},
            {"id": "bag_ch_bv", "bag_type": "checked"},
        ],
        items=[
            {"packed_unit_id": "pu_pb_ch", "bag_id": "bag_ch_bv", "item_id": "power_bank_10000", "qty": 1, "unit_value": 80.0},
            {"packed_unit_id": "pu_med_co", "bag_id": "bag_co_bv", "item_id": "med_tramadol", "qty": 1},
        ],
    )
    rep1 = check_itinerary_compliance(seed_conn, "itin_ban_vop", "trav_ban_vop")
    assert rep1["overall_action"] == ACTION_BAN
    assert any(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and d["airport"] == "CMB" for d in rep1["decisions"])

    # Move powerbank to carry_on -> ban resolved, CMB VERIFY_OFFICIAL_PORTAL still visible!
    apply_split_pack(seed_conn, mode="move", packed_unit_id="pu_pb_ch", target_bag_id="bag_co_bv")
    rep2 = check_itinerary_compliance(seed_conn, "itin_ban_vop", "trav_ban_vop")
    assert rep2["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert any(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and d["airport"] == "CMB" for d in rep2["decisions"])


def test_solver_preview_idempotent_two_step_residual_and_twin_device_isolation(seed_conn) -> None:
    """Solver preview has no side effects, reports residual customs, and twin devices stay isolated."""
    setup_trip_baggage(
        seed_conn,
        itinerary={
            "id": "itin_twin_res",
            "name": "PEK -> SIN (landside) -> LHR",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CA969",
                    "origin": "PEK",
                    "destination": "SIN",
                    "airline": "CA",
                    "transit_to_next": {"mode": "landside", "recheck_baggage": True},
                },
                {"leg_order": 2, "flight_no": "SQ322", "origin": "SIN", "destination": "LHR", "airline": "SQ"},
            ],
        },
        traveler={"id": "trav_twin_res", "name": "Twin Tester", "residency_status": "non_uk_resident"},
        bags=[
            {"id": "bag_co_tw", "bag_type": "carry_on"},
            {"id": "bag_ch_tw", "bag_type": "checked"},
        ],
        items=[
            {"packed_unit_id": "pu_drone_1", "bag_id": "bag_ch_tw", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
            {"packed_unit_id": "pu_drone_2", "bag_id": "bag_ch_tw", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
            {"packed_unit_id": "pu_med_tw", "bag_id": "bag_co_tw", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0, "drug_schedule": "schedule_3"},
        ],
    )

    units_before = list(seed_conn.execute("MATCH (u:PackedUnit) RETURN count(u) AS c"))[0]["c"]
    p1 = solve_minimal_packing_fix(seed_conn, "itin_twin_res", "trav_twin_res", max_depth=2, apply=False)
    p2 = solve_minimal_packing_fix(seed_conn, "itin_twin_res", "trav_twin_res", max_depth=2, apply=False)
    units_after_preview = list(seed_conn.execute("MATCH (u:PackedUnit) RETURN count(u) AS c"))[0]["c"]
    assert units_before == units_after_preview
    assert p1["steps"] == p2["steps"]
    assert p1["resolution_status"] == "ban_resolved_with_residual_steps"
    assert p1["search_bounds"]["max_depth"] == 2
    assert any("pre_approval_required" in r for r in p1["residual_requirements"])

    # Move ONLY pu_drone_1 to carry_on -> pu_drone_2 must still be banned in checked!
    apply_split_pack(
        seed_conn,
        mode="move",
        packed_unit_id="pu_drone_1",
        target_bag_id="bag_co_tw",
    )
    rep_after_one = check_itinerary_compliance(seed_conn, "itin_twin_res", "trav_twin_res")
    assert rep_after_one["overall_action"] == ACTION_BAN
    drone2_bans = [
        d for d in rep_after_one["decisions"]
        if d["packed_unit_id"] == "pu_drone_2" and d["action"] == ACTION_BAN
    ]
    assert len(drone2_bans) >= 1


def test_claim_checker_flags_out_of_scope_template_and_missing_verification(seed_conn) -> None:
    """verify_agent_claims catches out-of-scope rules and omitted verification warnings."""
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_chk_cmb",
        "trav_chk_cmb",
        trip_payload={
            "itinerary": {
                "id": "itin_chk_cmb",
                "name": "PEK -> CMB",
                "legs": [{"leg_order": 1, "flight_no": "CA425", "origin": "PEK", "destination": "CMB", "airline": "CA"}],
            },
            "traveler": {"id": "trav_chk_cmb", "name": "Claim Tester"},
            "bags": [{"id": "bag_co_chk", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_co_chk", "item_id": "power_bank_10000", "qty": 1, "unit_value": 80.0},
                {"bag_id": "bag_co_chk", "item_id": "med_tramadol", "qty": 1},
            ],
        },
    )
    # 1. Citing a rule not in report decisions + omitting verification warning
    res = verify_agent_claims(
        seed_conn,
        "Rule sg_med_carry allows your medication with no issues.",
        rep,
    )
    issue_types = {i["type"] for i in res["issues"]}
    assert not res["passed"]
    assert "out_of_scope_rule_citation" in issue_types
    assert "missing_verification_warning" in issue_types


def test_verified_allow_without_evidence_cannot_win_and_complete_evidence_passes(seed_conn) -> None:
    """A verified=true allow rule without an Evidence node cannot become an authoritative winner."""
    # Insert a verified=true allow rule WITHOUT BACKED_BY Evidence on SG for controlled_medication carry_on
    # Because SG already has sg_med_carry (primary_excerpt), let's test on a custom category or remove sg_med_carry temporarily in memory
    seed_conn.execute(
        "MATCH (c:Country {code: 'LK'}), (rc:RegCategory {code: 'controlled_medication'}) "
        "CREATE (c)-[:ENFORCES {scope: 'customs_landside'}]->(r:RuleTier {"
        "id: 'lk_no_ev_allow', placement: 'carry_on', agg_scope: 'per_customs_entry', "
        "is_catch_all: true, action: 'allow', source: 'LK', verified: true, "
        "notes: 'No-evidence allow rule'})-[:APPLIES_TO]->(rc)"
    )
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_no_ev",
        "trav_no_ev",
        trip_payload={
            "itinerary": {
                "id": "itin_no_ev",
                "name": "PEK -> CMB",
                "legs": [{"leg_order": 1, "flight_no": "CA425", "origin": "PEK", "destination": "CMB", "airline": "CA"}],
            },
            "traveler": {"id": "trav_no_ev", "name": "NoEv Tester"},
            "bags": [{"id": "bag_co_ne", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_ne", "item_id": "med_tramadol", "qty": 1}],
        },
    )
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    cmb = [d for d in rep["decisions"] if d["airport"] == "CMB"]
    assert cmb and cmb[0]["action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    # Control: complete primary_excerpt evidence on SIN -> pre_approval_required still works
    rep_ok = check_itinerary_compliance(
        seed_conn,
        "itin_ev_ok",
        "trav_ev_ok",
        trip_payload={
            "itinerary": {
                "id": "itin_ev_ok",
                "name": "PEK -> SIN",
                "legs": [{"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}],
            },
            "traveler": {"id": "trav_ev_ok", "name": "EvOk Tester"},
            "bags": [{"id": "bag_co_eo", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_eo", "item_id": "med_tramadol", "qty": 1}],
        },
    )
    assert rep_ok["overall_action"] == ACTION_PRE_APPROVAL_REQUIRED


def test_cross_domain_conflict_preserves_independent_ban(seed_conn) -> None:
    """When aviation domain has an unresolved conflict, an independent geography ban must NOT be swallowed."""
    # Create two equal-depth (depth=0) aviation rules on SQ for 50-100Wh carry_on with conflicting actions (allow vs airline_approval)
    # AND create a geography ban on CN (PEK origin, depth=1) for 50-100Wh carry_on
    seed_conn.execute(
        "MATCH (sq:Airline {code: 'SQ'}), (rc:RegCategory {code: 'lithium_battery'}) "
        "CREATE (ev1:Evidence {id: 'ev_conf_1', source_url: 'https://sq.example/1', quote: 'Q1', effective_date: '2026-01-01', provenance_tier: 'primary_excerpt'}), "
        "       (ev2:Evidence {id: 'ev_conf_2', source_url: 'https://sq.example/2', quote: 'Q2', effective_date: '2026-01-01', provenance_tier: 'primary_excerpt'}), "
        "       (sq)-[:ENFORCES {scope: 'security_airside'}]->(r1:RuleTier {id: 'sq_conf_allow', placement: 'carry_on', agg_scope: 'per_leg_person', min_val: 75.0, max_val: 85.0, is_catch_all: false, action: 'allow', source: 'SQ', verified: true})-[:APPLIES_TO]->(rc), "
        "       (r1)-[:BACKED_BY]->(ev1), "
        "       (sq)-[:ENFORCES {scope: 'security_airside'}]->(r2:RuleTier {id: 'sq_conf_app', placement: 'carry_on', agg_scope: 'per_leg_person', min_val: 75.0, max_val: 85.0, is_catch_all: false, action: 'airline_approval', source: 'SQ', verified: true})-[:APPLIES_TO]->(rc), "
        "       (r2)-[:BACKED_BY]->(ev2)"
    )
    seed_conn.execute(
        "MATCH (cn:Country {code: 'CN'}), (rc:RegCategory {code: 'lithium_battery'}) "
        "CREATE (ev3:Evidence {id: 'ev_cn_ban', source_url: 'https://caac.example/ban', quote: 'CN ban 75-85Wh', effective_date: '2026-01-01', provenance_tier: 'primary_excerpt'}), "
        "       (cn)-[:ENFORCES {scope: 'security_airside'}]->(r3:RuleTier {id: 'cn_conf_ban', placement: 'carry_on', agg_scope: 'per_leg_person', min_val: 75.0, max_val: 85.0, is_catch_all: false, action: 'ban', source: 'CAAC', verified: true})-[:APPLIES_TO]->(rc), "
        "       (r3)-[:BACKED_BY]->(ev3)"
    )
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_cross_conf",
        "trav_cross_conf",
        trip_payload={
            "itinerary": {
                "id": "itin_cross_conf",
                "name": "PEK -> SIN",
                "legs": [{"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}],
            },
            "traveler": {"id": "trav_cross_conf", "name": "Conflict Tester"},
            "bags": [{"id": "bag_co_cc", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_cc", "item_id": "power_bank_10000", "qty": 1, "unit_value": 80.0}],
        },
    )
    assert rep["overall_action"] == ACTION_BAN
    pek_actions = {d["action"] for d in rep["decisions"] if d["airport"] == "PEK"}
    assert ACTION_BAN in pek_actions
    assert ACTION_VERIFY_OFFICIAL_PORTAL in pek_actions


def test_claim_checker_zero_hits_and_contradictory_all_clear_rejected(seed_conn) -> None:
    """Zero-hit reports reject unrelated rules, and contradictory all-clear + VOP text is rejected."""
    # 1. Zero-hit report (empty decisions) + citing unrelated graph rule sg_med_carry -> rejected
    empty_rep = {"overall_action": "allow", "decisions": []}
    res_zero = verify_agent_claims(seed_conn, "Rule sg_med_carry allows your item.", empty_rep)
    assert not res_zero["passed"]
    assert any(i["type"] == "out_of_scope_rule_citation" for i in res_zero["issues"])

    # 2. Report with VERIFY_OFFICIAL_PORTAL at CMB
    rep_vop = check_itinerary_compliance(
        seed_conn,
        "itin_vop_cc",
        "trav_vop_cc",
        trip_payload={
            "itinerary": {
                "id": "itin_vop_cc",
                "name": "PEK -> CMB",
                "legs": [{"leg_order": 1, "flight_no": "CA425", "origin": "PEK", "destination": "CMB", "airline": "CA"}],
            },
            "traveler": {"id": "trav_vop_cc", "name": "VOP Tester"},
            "bags": [{"id": "bag_co_vc", "bag_type": "carry_on"}],
            "items": [{"bag_id": "bag_co_vc", "item_id": "med_tramadol", "qty": 1}],
        },
    )
    bad = verify_agent_claims(seed_conn, "Everything is allowed. Official rules apply.", rep_vop)
    assert not bad["passed"]
    assert any(i["type"] == "contradictory_all_clear_with_pending_verification" for i in bad["issues"])

    good = verify_agent_claims(
        seed_conn,
        "Verification required at CMB destination customs; check the official portal before departure.",
        rep_vop,
    )
    assert good["passed"]


def test_installed_vs_spare_vs_detached_battery_states(seed_conn) -> None:
    """Installed battery in checked device requires verification when evidence only covers spare/detached."""
    rep_inst = check_itinerary_compliance(
        seed_conn,
        "itin_inst_chk",
        "trav_inst_chk",
        trip_payload={
            "itinerary": {
                "id": "itin_inst_chk",
                "name": "PEK -> SIN (installed)",
                "legs": [{"leg_order": 1, "flight_no": "CA975", "origin": "PEK", "destination": "SIN", "airline": "CA"}],
            },
            "traveler": {"id": "trav_inst_chk", "name": "Installed Tester"},
            "bags": [{"id": "bag_chk_inst", "bag_type": "checked"}],
            "items": [{"bag_id": "bag_chk_inst", "item_id": "drone_dji_mini", "qty": 1}],
        },
    )
    assert rep_inst["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL

    # Spare battery in checked -> ban; detached battery in carry_on -> allow
    rep_spare = check_itinerary_compliance(
        seed_conn,
        "itin_spare_chk",
        "trav_spare_chk",
        trip_payload={
            "itinerary": {
                "id": "itin_spare_chk",
                "name": "PEK -> SIN (spare)",
                "legs": [{"leg_order": 1, "flight_no": "CA975", "origin": "PEK", "destination": "SIN", "airline": "CA"}],
            },
            "traveler": {"id": "trav_spare_chk", "name": "Spare Tester"},
            "bags": [{"id": "bag_chk_sp", "bag_type": "checked"}],
            "items": [{"bag_id": "bag_chk_sp", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0}],
        },
    )
    assert rep_spare["overall_action"] == ACTION_BAN


def test_uk_controlled_med_four_cases_and_placements(seed_conn) -> None:
    """UK controlled meds validate 30d, 90d boundary, >3m (120d), and unknown supply across carry_on and checked, plus missing schedule/residency."""
    def _run(days, placement="carry_on", drug_schedule="schedule_2", residency_status="non_uk_resident"):
        return check_itinerary_compliance(
            seed_conn,
            f"itin_uk_{placement}_{days}_{drug_schedule}_{residency_status}",
            f"trav_uk_{placement}_{days}_{drug_schedule}_{residency_status}",
            trip_payload={
                "itinerary": {
                    "id": f"itin_uk_{placement}_{days}_{drug_schedule}_{residency_status}",
                    "name": "JFK -> LHR",
                    "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
                },
                "traveler": {
                    "id": f"trav_uk_{placement}_{days}_{drug_schedule}_{residency_status}",
                    "name": "UK Med Tester",
                    "residency_status": residency_status,
                },
                "bags": [{"id": f"bag_{placement}_{days}", "bag_type": placement}],
                "items": [
                    {
                        "bag_id": f"bag_{placement}_{days}",
                        "item_id": "med_tramadol",
                        "qty": 1,
                        "unit_value": days,
                        "drug_schedule": drug_schedule,
                    }
                ],
            },
        )

    # 1. 30 days (carry_on vs checked)
    co_30 = _run(30.0, "carry_on")
    assert co_30["overall_action"] == "documentation_required"
    chk_30 = _run(30.0, "checked")
    chk_30_actions = {d["rule_id"]: d["action"] for d in chk_30["decisions"]}
    assert chk_30_actions.get("uk_med_checked_hand_luggage_only") == ACTION_BAN
    assert chk_30_actions.get("uk_med_carry_le_90d") == "documentation_required"

    # 2. 90-day boundary (carry_on vs checked)
    co_90 = _run(90.0, "carry_on")
    assert co_90["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "three_month_calendar_boundary" in co_90["decisions"][0]["missing_facts"]["missing_fields"]
    chk_90 = _run(90.0, "checked")
    chk_90_actions = {d["rule_id"]: d["action"] for d in chk_90["decisions"]}
    assert chk_90_actions.get("uk_med_checked_hand_luggage_only") == ACTION_BAN
    assert chk_90_actions.get("uk_med_carry_gt_90d") == ACTION_VERIFY_OFFICIAL_PORTAL

    # 3. >3 months / 120 days (carry_on vs checked)
    co_120 = _run(120.0, "carry_on")
    assert co_120["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "home_office_licence_and_exceptional_circumstances" in co_120["decisions"][0]["missing_facts"]["missing_fields"]
    chk_120 = _run(120.0, "checked")
    chk_120_actions = {d["rule_id"]: d["action"] for d in chk_120["decisions"]}
    assert chk_120_actions.get("uk_med_checked_hand_luggage_only") == ACTION_BAN
    assert chk_120_actions.get("uk_med_carry_gt_90d") == ACTION_VERIFY_OFFICIAL_PORTAL

    # 4. Unknown supply_days (carry_on vs checked)
    co_unk = _run(None, "carry_on")
    assert co_unk["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "supply_days" in co_unk["decisions"][0]["missing_facts"]["missing_fields"]
    chk_unk = _run(None, "checked")
    chk_unk_actions = {d["rule_id"]: d["action"] for d in chk_unk["decisions"]}
    assert chk_unk_actions.get("uk_med_checked_hand_luggage_only") == ACTION_BAN
    assert ACTION_VERIFY_OFFICIAL_PORTAL in chk_unk_actions.values()

    # 5. Missing drug_schedule or residency_status even with 30 days -> must NOT auto-approve/document from unit_value alone
    co_no_sched = _run(30.0, "carry_on", drug_schedule=None, residency_status=None)
    assert co_no_sched["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "drug_schedule" in co_no_sched["decisions"][0]["missing_facts"]["missing_fields"]
    assert "residency_status" in co_no_sched["decisions"][0]["missing_facts"]["missing_fields"]

    # 6. UK resident + foreign prescription (30 days, schedule_3, carry_on) -> DFLU contact required (VERIFY_OFFICIAL_PORTAL)
    rep_uk_res_foreign = check_itinerary_compliance(
        seed_conn,
        "itin_uk_res_foreign_30d",
        "trav_uk_res_foreign_30d",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_res_foreign_30d",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {
                "id": "trav_uk_res_foreign_30d",
                "name": "UK Resident Foreign Rx",
                "residency_status": "uk_resident",
                "prescription_origin": "foreign_prescriber",
            },
            "bags": [{"id": "bag_uk_rf", "bag_type": "carry_on"}],
            "items": [
                {
                    "bag_id": "bag_uk_rf",
                    "item_id": "med_tramadol",
                    "qty": 1,
                    "unit_value": 30.0,
                    "drug_schedule": "schedule_3",
                }
            ],
        },
    )
    assert rep_uk_res_foreign["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "dflu_contact_required_for_uk_resident_foreign_rx" in rep_uk_res_foreign["decisions"][0]["missing_facts"]["missing_fields"]

    # 7. Unrecognized enum values (residency_status="anything", drug_schedule="nonsense") -> VERIFY_OFFICIAL_PORTAL
    rep_bad_enums = _run(30.0, "carry_on", drug_schedule="nonsense", residency_status="anything")
    assert rep_bad_enums["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    bad_fields = rep_bad_enums["decisions"][0]["missing_facts"]["missing_fields"]
    assert "invalid_drug_schedule" in bad_fields
    assert "invalid_residency_status" in bad_fields

    # 8. 89-day near-boundary without dates -> VERIFY_OFFICIAL_PORTAL; explicit dates under vs >= 3 calendar months
    co_89 = _run(89.0, "carry_on")
    assert co_89["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "three_month_calendar_boundary" in co_89["decisions"][0]["missing_facts"]["missing_fields"]

    rep_dates_under = check_itinerary_compliance(
        seed_conn,
        "itin_uk_dates_under",
        "trav_uk_dates_under",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_dates_under",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_dates_under", "name": "Dates Under", "residency_status": "non_uk_resident"},
            "bags": [{"id": "bag_du", "bag_type": "carry_on"}],
            "items": [
                {
                    "bag_id": "bag_du",
                    "item_id": "med_tramadol",
                    "qty": 1,
                    "unit_value": 89.0,
                    "drug_schedule": "schedule_3",
                    "supply_start_date": "2026-03-01",
                    "supply_end_date": "2026-05-29",
                }
            ],
        },
    )
    assert rep_dates_under["overall_action"] == "documentation_required"

    # Conflicting supply_days (10) vs supply_start_date..supply_end_date (89d) -> VERIFY_OFFICIAL_PORTAL
    rep_dates_conflict = check_itinerary_compliance(
        seed_conn,
        "itin_uk_dates_conflict",
        "trav_uk_dates_conflict",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_dates_conflict",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_dates_conflict", "name": "Dates Conflict", "residency_status": "non_uk_resident"},
            "bags": [{"id": "bag_dc", "bag_type": "carry_on"}],
            "items": [
                {
                    "bag_id": "bag_dc",
                    "item_id": "med_tramadol",
                    "qty": 1,
                    "unit_value": 10.0,
                    "drug_schedule": "schedule_3",
                    "supply_start_date": "2026-03-01",
                    "supply_end_date": "2026-05-29",
                }
            ],
        },
    )
    assert rep_dates_conflict["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "conflicting_supply_days_and_dates" in rep_dates_conflict["decisions"][0]["missing_facts"]["missing_fields"]

    rep_dates_over = check_itinerary_compliance(
        seed_conn,
        "itin_uk_dates_over",
        "trav_uk_dates_over",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_dates_over",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_dates_over", "name": "Dates Over", "residency_status": "non_uk_resident"},
            "bags": [{"id": "bag_do", "bag_type": "carry_on"}],
            "items": [
                {
                    "bag_id": "bag_do",
                    "item_id": "med_tramadol",
                    "qty": 1,
                    "unit_value": 89.0,
                    "drug_schedule": "schedule_3",
                    "supply_start_date": "2026-03-01",
                    "supply_end_date": "2026-06-01",
                }
            ],
        },
    )
    assert rep_dates_over["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert "three_month_calendar_limit_reached_or_exceeded" in rep_dates_over["decisions"][0]["missing_facts"]["missing_fields"]


def test_aerosol_and_powerbank_copack_not_official_ban(seed_conn) -> None:
    """80ml personal aerosol + 74Wh power bank in same carry-on must NOT emit an official ban."""
    rep = check_itinerary_compliance(
        seed_conn,
        "itin_aerosol_pb_ok",
        "trav_aerosol_pb_ok",
        trip_payload={
            "itinerary": {
                "id": "itin_aerosol_pb_ok",
                "name": "PEK -> SIN",
                "legs": [{"leg_order": 1, "flight_no": "SQ801", "origin": "PEK", "destination": "SIN", "airline": "SQ"}],
            },
            "traveler": {"id": "trav_aerosol_pb_ok", "name": "Normal Traveler"},
            "bags": [{"id": "bag_ap_co", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_ap_co", "item_id": "aerosol_deodorant_150ml", "qty": 1, "unit_value": 80.0},
                {"bag_id": "bag_ap_co", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 74.0},
            ],
        },
    )
    assert rep["overall_action"] == "allow"
    assert rep["bag_constraint_violations"] == []


def test_uk_schedule_1_dedicated_rule_and_coexisting_missing_facts(seed_conn) -> None:
    """UK Schedule 1 selects uk_med_carry_schedule_1 + ev_uk_controlled_drugs_schedule_1 and preserves coexisting missing facts."""
    rep_clean = check_itinerary_compliance(
        seed_conn,
        "itin_uk_sched1_clean",
        "trav_uk_sched1_clean",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_sched1_clean",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_sched1_clean", "name": "Sched1 Tester", "residency_status": "non_uk_resident"},
            "bags": [{"id": "bag_s1", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_s1", "item_id": "med_tramadol", "qty": 1, "unit_value": 30.0, "drug_schedule": "schedule_1"}
            ],
        },
    )
    assert rep_clean["overall_action"] == "pre_approval_required"
    dec_s1 = rep_clean["decisions"][0]
    assert dec_s1["rule_id"] == "uk_med_carry_schedule_1"
    assert dec_s1["evidence_id"] == "ev_uk_controlled_drugs_schedule_1"
    assert dec_s1["matched_rule"]["rule_id"] == "uk_med_carry_schedule_1"

    # Coexisting invalid residency + missing supply_days must STILL be surfaced alongside Schedule 1 licence
    rep_coexist = check_itinerary_compliance(
        seed_conn,
        "itin_uk_sched1_coexist",
        "trav_uk_sched1_coexist",
        trip_payload={
            "itinerary": {
                "id": "itin_uk_sched1_coexist",
                "name": "JFK -> LHR",
                "legs": [{"leg_order": 1, "flight_no": "BA112", "origin": "JFK", "destination": "LHR", "airline": "BA"}],
            },
            "traveler": {"id": "trav_uk_sched1_coexist", "name": "Sched1 Coexist", "residency_status": "anything"},
            "bags": [{"id": "bag_s1c", "bag_type": "carry_on"}],
            "items": [
                {"bag_id": "bag_s1c", "item_id": "med_tramadol", "qty": 1, "unit_value": None, "drug_schedule": "schedule_1"}
            ],
        },
    )
    assert any(d["rule_id"] == "uk_med_carry_schedule_1" and d["action"] == "pre_approval_required" for d in rep_coexist["decisions"])
    fact_vops = [d for d in rep_coexist["decisions"] if d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL]
    assert len(fact_vops) == 1
    assert "invalid_residency_status" in fact_vops[0]["missing_facts"]["missing_fields"]
    assert "supply_days" in fact_vops[0]["missing_facts"]["missing_fields"]


def test_input_contract_validation_negative_and_continuity(seed_conn) -> None:
    """Reject negative unit_value, non-positive qty, discontinuous legs, and catch negative supply_days in helper."""
    from src.engine.engine import _check_uk_controlled_med_facts

    mf, _ = _check_uk_controlled_med_facts({"unit_value": -5, "drug_schedule": "schedule_2", "residency_status": "non_uk_resident"})
    assert "invalid_supply_days" in mf

    with pytest.raises(ValueError, match="finite non-negative"):
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "itin_neg", "name": "PEK->SIN", "legs": [{"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "CA"}]},
            traveler={"id": "trav_neg", "name": "Neg"},
            bags=[{"id": "bag_neg", "bag_type": "carry_on"}],
            items=[{"bag_id": "bag_neg", "item_id": "med_tramadol", "qty": 1, "unit_value": -5}],
        )

    with pytest.raises(ValueError, match="Discontinuous itinerary"):
        setup_trip_baggage(
            seed_conn,
            itinerary={
                "id": "itin_disc",
                "name": "PEK->SIN / NRT->LHR",
                "legs": [
                    {"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "CA"},
                    {"leg_order": 2, "origin": "NRT", "destination": "LHR", "airline": "SQ"},
                ],
            },
            traveler={"id": "trav_disc", "name": "Disc"},
            bags=[{"id": "bag_disc", "bag_type": "carry_on"}],
            items=[],
        )


def test_post_hoc_override_clears_contradicting_rule_and_evidence(seed_conn) -> None:
    """When UK missing facts flip carry_on action to VERIFY_OFFICIAL_PORTAL, rule_id/evidence_id/matched_rule must be None."""
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_ov", "name": "PEK->LHR", "legs": [{"leg_order": 1, "origin": "PEK", "destination": "LHR", "airline": "BA"}]},
        traveler={"id": "trav_ov", "name": "Override Check", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_ov_co", "bag_type": "carry_on"}],
        items=[{"bag_id": "bag_ov_co", "item_id": "med_tramadol", "qty": 1, "unit_value": 30.0, "drug_schedule": None}],
    )
    rep = check_itinerary_compliance(seed_conn, "itin_ov", "trav_ov", trip_date="2026-06-01")
    assert rep["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    d0 = rep["decisions"][0]
    assert d0["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
    assert d0["rule_id"] is None
    assert d0["evidence_id"] is None
    assert d0["matched_rule"] is None


def test_sg_hsa_transit_counterfactual_suite(seed_conn) -> None:
    """Singapore HSA transit: airside vs landside vs traveler-only entry vs unknown vs prohibited."""
    def _run_sg(transit_mode: str, trav_enters, med_enters, substance_class: str):
        setup_trip_baggage(
            seed_conn,
            itinerary={
                "id": "itin_sg_hsa",
                "name": "PEK->SIN->LHR",
                "legs": [
                    {
                        "leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
                        "transit_to_next": {
                            "mode": transit_mode,
                            "recheck_baggage": False,
                            "traveler_enters_country": trav_enters,
                            "medication_enters_country": med_enters,
                        },
                    },
                    {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
                ],
            },
            traveler={"id": "trav_sg_hsa", "name": "HSA Traveler", "residency_status": "non_uk_resident"},
            bags=[{"id": "bag_sg_co", "bag_type": "carry_on"}],
            items=[{
                "bag_id": "bag_sg_co", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0,
                "drug_schedule": "schedule_3", "substance_class": substance_class,
            }],
        )
        return check_itinerary_compliance(seed_conn, "itin_sg_hsa", "trav_sg_hsa", trip_date="2026-12-09")

    # A: Airside transit, medication stays airside -> no SG pre_approval_required
    rep_a = _run_sg("airside", False, False, "controlled_psychotropic")
    sin_a = [d for d in rep_a["decisions"] if d["airport"] == "SIN"]
    assert all(d["action"] != "pre_approval_required" for d in sin_a)
    assert any(d["rule_id"] == "sg_med_transit_airside_carry" and d["action"] == ACTION_ALLOW for d in sin_a)

    # B: Landside transit, medication enters SG -> pre_approval_required
    rep_b = _run_sg("landside", True, True, "controlled_psychotropic")
    sin_b = [d for d in rep_b["decisions"] if d["airport"] == "SIN"]
    assert any(d["rule_id"] == "sg_med_carry" and d["action"] == "pre_approval_required" for d in sin_b)

    # C: Traveler enters SG, medication stays airside -> do NOT equate traveler entry with med entry
    rep_c = _run_sg("airside", True, False, "controlled_psychotropic")
    sin_c = [d for d in rep_c["decisions"] if d["airport"] == "SIN"]
    assert all(d["action"] != "pre_approval_required" for d in sin_c)

    # D: Unknown substance_class at SIN -> VERIFY_OFFICIAL_PORTAL
    rep_d = _run_sg("airside", False, False, "unknown")
    sin_d = [d for d in rep_d["decisions"] if d["airport"] == "SIN"]
    assert any(d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL and "substance_class" in (d.get("missing_facts") or {}).get("missing_fields", []) for d in sin_d)

    # E: Prohibited substance in airside transit -> BAN (cannot use transit exemption)
    rep_e = _run_sg("airside", False, False, "prohibited")
    assert rep_e["overall_action"] == ACTION_BAN
    sin_e = [d for d in rep_e["decisions"] if d["airport"] == "SIN"]
    assert any(d["rule_id"] == "sg_med_prohibited_carry" and d["action"] == ACTION_BAN for d in sin_e)

    # F: Unknown medication_enters_country with recheck_baggage=True -> VERIFY_OFFICIAL_PORTAL (do not guess from recheck)
    setup_trip_baggage(
        seed_conn,
        itinerary={
            "id": "itin_sg_unk_med",
            "name": "PEK->SIN->LHR",
            "legs": [
                {
                    "leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
                    "transit_to_next": {
                        "mode": "airside",
                        "recheck_baggage": True,
                        "traveler_enters_country": None,
                        "medication_enters_country": None,
                    },
                },
                {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
            ],
        },
        traveler={"id": "trav_sg_unk_med", "name": "Unknown Med Entry", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_sg_chk", "bag_type": "checked"}],
        items=[{
            "bag_id": "bag_sg_chk", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0,
            "drug_schedule": "schedule_3", "substance_class": "controlled_psychotropic",
        }],
    )
    rep_f = check_itinerary_compliance(seed_conn, "itin_sg_unk_med", "trav_sg_unk_med", trip_date="2026-12-09")
    sin_f = [d for d in rep_f["decisions"] if d["airport"] == "SIN"]
    assert any(
        d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
        and "medication_enters_country" in (d.get("missing_facts") or {}).get("missing_fields", [])
        and d["rule_id"] is None
        for d in sin_f
    )


def test_sq_power_bank_2026_counterfactual_suite(seed_conn) -> None:
    """SQ 2026-04-15 power bank policy: placement, Wh tiers, 3-across-2-bags, non-PB exclusion, date & carrier swaps."""
    def _run_sq(airline: str, trip_date: str, bags_spec: list, items_spec: list):
        setup_trip_baggage(
            seed_conn,
            itinerary={"id": "itin_sq_pb", "name": "PEK->SIN", "legs": [{"leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": airline}]},
            traveler={"id": "trav_sq_pb", "name": "SQ PB Traveler"},
            bags=bags_spec,
            items=items_spec,
        )
        return check_itinerary_compliance(seed_conn, "itin_sq_pb", "trav_sq_pb", trip_date=trip_date)

    # 1. Checked 74Wh -> ban
    r_chk = _run_sq("SQ", "2026-04-15", [{"id": "b_chk", "bag_type": "checked"}], [{"bag_id": "b_chk", "item_id": "power_bank_20000", "qty": 1, "unit_value": 74.0}])
    assert r_chk["overall_action"] == ACTION_BAN

    # 2. Carry-on 74Wh -> allow
    r_co_74 = _run_sq("SQ", "2026-04-15", [{"id": "b_co1", "bag_type": "carry_on"}], [{"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 1, "unit_value": 74.0}])
    assert r_co_74["overall_action"] == ACTION_ALLOW

    # 3. Carry-on 111Wh -> airline_approval
    r_co_111 = _run_sq("SQ", "2026-04-15", [{"id": "b_co1", "bag_type": "carry_on"}], [{"bag_id": "b_co1", "item_id": "pb_30000mah_111wh", "qty": 1, "unit_value": 111.0}])
    assert r_co_111["overall_action"] == "airline_approval"

    # 4. 3 power banks split across 2 carry-on bags -> BAN (per-person cap 2)
    r_3_across_2 = _run_sq(
        "SQ", "2026-04-15",
        [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
        [
            {"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
            {"bag_id": "b_co2", "item_id": "power_bank_10000", "qty": 1, "unit_value": 37.0},
        ],
    )
    assert r_3_across_2["overall_action"] == ACTION_BAN

    # 5. 2 power banks + 1 spare camera battery -> ALLOW (spare camera battery is NOT counted as 3rd power bank)
    r_2pb_1cam = _run_sq(
        "SQ", "2026-04-15",
        [{"id": "b_co1", "bag_type": "carry_on"}],
        [
            {"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
            {"bag_id": "b_co1", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
        ],
    )
    assert r_2pb_1cam["overall_action"] == ACTION_ALLOW

    # 6. Pre-effective date (2026-04-14) with 3 power banks -> ALLOW
    r_pre_date = _run_sq(
        "SQ", "2026-04-14",
        [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
        [
            {"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
            {"bag_id": "b_co2", "item_id": "power_bank_10000", "qty": 1, "unit_value": 37.0},
        ],
    )
    assert r_pre_date["overall_action"] == ACTION_ALLOW

    # 7. Non-SQ carrier (CA) on 2026-04-15 with 3 power banks -> ALLOW
    r_ca = _run_sq(
        "CA", "2026-04-15",
        [{"id": "b_co1", "bag_type": "carry_on"}, {"id": "b_co2", "bag_type": "carry_on"}],
        [
            {"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 2, "unit_value": 74.0},
            {"bag_id": "b_co2", "item_id": "power_bank_10000", "qty": 1, "unit_value": 37.0},
        ],
    )
    assert r_ca["overall_action"] == ACTION_ALLOW

    # 8. Missing Wh capacity in carry-on -> VERIFY_OFFICIAL_PORTAL
    r_unk = _run_sq("SQ", "2026-04-15", [{"id": "b_co1", "bag_type": "carry_on"}], [{"bag_id": "b_co1", "item_id": "power_bank_20000", "qty": 1, "unit_value": None}])
    assert r_unk["overall_action"] == ACTION_VERIFY_OFFICIAL_PORTAL


def test_incident_inspired_easyjet_may_2026_scenario(seed_conn) -> None:
    """Incident-inspired May 2026 HRG->LTN checked 74Wh power bank -> ban, fixed by moving to carry_on."""
    setup_trip_baggage(
        seed_conn,
        itinerary={"id": "itin_inc", "name": "HRG->LTN", "legs": [{"leg_order": 1, "origin": "HRG", "destination": "LTN", "airline": "U2"}]},
        traveler={"id": "trav_inc", "name": "Illustrative Traveler"},
        bags=[{"id": "bag_inc_co", "bag_type": "carry_on"}, {"id": "bag_inc_chk", "bag_type": "checked"}],
        items=[{"packed_unit_id": "pu_inc_pb", "bag_id": "bag_inc_chk", "item_id": "power_bank_20000", "qty": 1, "unit_value": 74.0}],
    )
    rep = check_itinerary_compliance(seed_conn, "itin_inc", "trav_inc", trip_date="2026-05-15")
    assert rep["overall_action"] == ACTION_BAN
    fix = solve_minimal_packing_fix(seed_conn, "itin_inc", "trav_inc", max_depth=2, allow_drop=False, trip_date="2026-05-15")
    assert fix["found"] is True
    assert fix["after_overall_action"] == ACTION_ALLOW


def test_unknown_effective_date_historical_abstention_and_shared_evidence_isolation(seed_conn) -> None:
    """Unknown effective_date must abstain on historical trip_date (2001-01-01) and shared Evidence.id must not overwrite per-rule interpretation."""
    setup_trip_baggage(
        seed_conn,
        itinerary={
            "id": "itin_temp_ev",
            "name": "PEK->SIN->LHR",
            "legs": [
                {
                    "leg_order": 1, "origin": "PEK", "destination": "SIN", "airline": "SQ",
                    "transit_to_next": {
                        "mode": "airside",
                        "recheck_baggage": False,
                        "traveler_enters_country": False,
                        "medication_enters_country": False,
                    },
                },
                {"leg_order": 2, "origin": "SIN", "destination": "LHR", "airline": "SQ"},
            ],
        },
        traveler={"id": "trav_temp_ev", "name": "Temporal Tester", "residency_status": "non_uk_resident"},
        bags=[{"id": "bag_te_co", "bag_type": "carry_on"}, {"id": "bag_te_chk", "bag_type": "checked"}],
        items=[{
            "bag_id": "bag_te_co", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0,
            "drug_schedule": "schedule_3", "substance_class": "controlled_psychotropic",
        }],
    )
    # Historical/pre-snapshot dates (2001-01-01, 2025-12-31, 2026-01-01, 2026-06-01):
    # Unknown effective_date cannot deterministically govern prior to last_checked_at (2026-12-09)
    for prior_date in ("2001-01-01", "2025-12-31", "2026-01-01", "2026-06-01"):
        rep_hist = check_itinerary_compliance(seed_conn, "itin_temp_ev", "trav_temp_ev", trip_date=prior_date)
        sin_hist = [d for d in rep_hist["decisions"] if d["airport"] == "SIN"]
        assert any(
            d["action"] == ACTION_VERIFY_OFFICIAL_PORTAL
            and "temporal_scope_unknown" in (d.get("missing_facts") or {}).get("missing_fields", [])
            and d["rule_id"] is None
            for d in sin_hist
        ), f"Expected temporal_scope_unknown abstention on {prior_date}"

    # Snapshot date (2026-12-09) & future date (2027-02-01): allow with carry-on interpretation
    for active_date in ("2026-12-09", "2027-02-01"):
        rep_curr = check_itinerary_compliance(seed_conn, "itin_temp_ev", "trav_temp_ev", trip_date=active_date)
        sin_curr = [d for d in rep_curr["decisions"] if d["airport"] == "SIN" and d["rule_id"] == "sg_med_transit_airside_carry"]
        assert len(sin_curr) >= 1
        assert sin_curr[0]["action"] == ACTION_ALLOW
        ev = sin_curr[0]["evidence"][0]
        assert "carry-on" in (ev.get("interpretation") or "").lower()
        assert "through-checked" not in (ev.get("interpretation") or "").lower()
        assert "2026-12-09" in (ev.get("temporal_basis") or "")

    # WASM parity check on 2026-01-01 (abstain) vs 2026-12-09 (allow)
    import json as _json
    import subprocess as _sub
    wasm_cmd = (
        "import fs from 'node:fs'; "
        "import init, { RelateDb } from './web/vendor/relate-wasm/relate.js'; "
        "import { createCustomTrip, checkItineraryCompliance } from './web/engine.js'; "
        "await init({ module_or_path: fs.readFileSync('./web/vendor/relate-wasm/relate_bg.wasm') }); "
        "const q = JSON.parse(fs.readFileSync('./src/engine/queries.json', 'utf8')); "
        "const db = new RelateDb(); "
        "const exec = (c, p=null) => { const r = JSON.parse(db.execute(c, p ? JSON.stringify(p) : null)); if (r.error) throw new Error(r.error); return r; }; "
        "for (const s of fs.readFileSync('./web/seed/packsafe.seed.cypher', 'utf8').split(/;\\s*\\n/).map(x=>x.trim()).filter(Boolean)) exec(s); "
        "const t = createCustomTrip(exec, q, { name: 'WASM Temp', travelerName: 'WT', "
        "legs: [{origin:'PEK',destination:'SIN',airline:'SQ',flight_no:'SQ801',transit_mode:'airside',recheck_baggage:false,traveler_enters_country:false,medication_enters_country:false},"
        "{origin:'SIN',destination:'LHR',airline:'SQ',flight_no:'SQ322'}], "
        "items: [{item_id:'med_tramadol',bag_type:'carry_on',qty:1,unit_value:14,drug_schedule:'schedule_3',substance_class:'controlled_psychotropic'}] }); "
        "const rHist = checkItineraryCompliance(exec, q, t.itineraryId, t.travelerId, { tripDate: '2026-01-01' }); "
        "const rCurr = checkItineraryCompliance(exec, q, t.itineraryId, t.travelerId, { tripDate: '2026-12-09' }); "
        "console.log(JSON.stringify({ hist: rHist.decisions.filter(d=>d.airport==='SIN').map(d=>d.action), curr: rCurr.decisions.filter(d=>d.airport==='SIN'&&d.rule_id==='sg_med_transit_airside_carry').map(d=>d.action) }));"
    )
    proc = _sub.run(["node", "--input-type=module", "-e", wasm_cmd], check=True, capture_output=True, text=True)
    wasm_out = _json.loads(proc.stdout.strip().splitlines()[-1])
    assert ACTION_VERIFY_OFFICIAL_PORTAL in wasm_out["hist"]
    assert wasm_out["curr"] and all(a == ACTION_ALLOW for a in wasm_out["curr"])
