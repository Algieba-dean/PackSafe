"""Regression tests for Ticket 1-4 contracts, adversarial Claim Checker, dual plans, and cross-runtime parity."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from src.engine import (
    check_itinerary_compliance,
    open_store,
    setup_trip_baggage,
    solve_minimal_packing_fix,
)
from src.engine.guardrails import verify_agent_claims
from src.eval.same_evidence_eval import evaluate_holdout
from src.mcp_server.server import create_server

SEED_DB = Path("store/packsafe.seed.rl")


@pytest.fixture()
def work_conn(tmp_path: Path):
    db_copy = tmp_path / "packsafe.work.rl"
    shutil.copy2(SEED_DB, db_copy)
    conn = open_store(db_copy)
    try:
        yield conn, db_copy
    finally:
        conn.close()


def test_decision_and_checkpoint_ids_unique_across_scopes_and_revisits(work_conn: tuple[Any, Path]) -> None:
    conn, _ = work_conn
    # PEK -> SIN (landside, recheck=true) -> BKK (airside, recheck=false) -> SIN (landside, recheck=true) -> LHR
    # SIN is visited twice AND Leg 1 SIN has both transit_security and transit_customs!
    rep = check_itinerary_compliance(
        conn,
        "itin_double_sin",
        "trav_double_sin",
        trip_payload={
            "itinerary": {
                "id": "itin_double_sin",
                "name": "PEK -> SIN -> BKK -> SIN -> LHR",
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
                        "flight_no": "SQ706",
                        "origin": "SIN",
                        "destination": "BKK",
                        "airline": "SQ",
                        "transit_to_next": {"mode": "airside", "recheck_baggage": False},
                    },
                    {
                        "leg_order": 3,
                        "flight_no": "SQ709",
                        "origin": "BKK",
                        "destination": "SIN",
                        "airline": "SQ",
                        "transit_to_next": {"mode": "landside", "recheck_baggage": True},
                    },
                    {
                        "leg_order": 4,
                        "flight_no": "SQ322",
                        "origin": "SIN",
                        "destination": "LHR",
                        "airline": "SQ",
                    },
                ],
            },
            "traveler": {"id": "trav_double_sin", "name": "Double SIN"},
            "bags": [{"id": "bag_ds_co", "bag_type": "carry_on"}],
            "items": [
                {"packed_unit_id": "pu_ds_med", "bag_id": "bag_ds_co", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0},
                {"packed_unit_id": "pu_ds_liq", "bag_id": "bag_ds_co", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
            ],
        },
    )
    decisions = rep["decisions"]
    dec_ids = [d["decision_id"] for d in decisions]
    assert len(dec_ids) == len(set(dec_ids)), "Every decision_id must be unique"

    sin_leg1_sec = [d for d in decisions if d["airport"] == "SIN" and d["leg_order"] == 1 and d["checkpoint_type"] == "transit_security"]
    sin_leg1_cust = [d for d in decisions if d["airport"] == "SIN" and d["leg_order"] == 1 and d["checkpoint_type"] == "transit_customs"]
    sin_leg3_cust = [d for d in decisions if d["airport"] == "SIN" and d["leg_order"] == 3 and d["checkpoint_type"] == "transit_customs"]
    assert sin_leg1_sec and sin_leg1_cust and sin_leg3_cust
    assert sin_leg1_sec[0]["checkpoint_id"] != sin_leg1_cust[0]["checkpoint_id"]
    assert sin_leg1_cust[0]["checkpoint_id"] != sin_leg3_cust[0]["checkpoint_id"]

    # Check 1-record-1-explanation fields
    for d in decisions:
        assert d["triggered_facts"]["leg_order"] == d["leg_order"]
        assert d["selection_reason"]
        if d["action"] != "VERIFY_OFFICIAL_PORTAL":
            assert d["matched_rule"] is not None
            assert len(d["candidate_rules_compared"]) >= 1
            assert d["provenance_trace"]["cypher_query"]


def test_remaining_obligations_preserve_checkpoint_ids_after_ban_fix(work_conn: tuple[Any, Path]) -> None:
    conn, _ = work_conn
    # PEK -> SIN (landside, recheck=true) -> CMB with:
    # - 120ml shampoo in carry-on (ban)
    # - Codeine in carry-on (SIN pre_approval_required, CMB VERIFY_OFFICIAL_PORTAL)
    rep_before = check_itinerary_compliance(
        conn,
        "itin_oblig_keep",
        "trav_oblig_keep",
        trip_payload={
            "itinerary": {
                "id": "itin_oblig_keep",
                "name": "PEK -> SIN -> CMB",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "SQ801",
                        "origin": "PEK",
                        "destination": "SIN",
                        "airline": "SQ",
                        "transit_to_next": {"mode": "landside", "recheck_baggage": True, "traveler_enters_country": True, "medication_enters_country": True},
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
            "traveler": {"id": "trav_oblig_keep", "name": "Obligations Tester"},
            "bags": [
                {"id": "bag_ok_co", "bag_type": "carry_on"},
                {"id": "bag_ok_ch", "bag_type": "checked"},
            ],
            "items": [
                {"packed_unit_id": "pu_ok_liq", "bag_id": "bag_ok_co", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
                {"packed_unit_id": "pu_ok_battery", "bag_id": "bag_ok_ch", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
                {"packed_unit_id": "pu_ok_med", "bag_id": "bag_ok_co", "item_id": "controlled_painkiller", "qty": 1, "substance_class": "controlled_psychotropic"},
            ],
        },
    )
    assert rep_before["overall_action"] == "ban"
    assert len(rep_before["pending_approvals"]) >= 1
    assert len(rep_before["pending_verifications"]) >= 1

    sin_med_cp_before = {a["checkpoint_id"] for a in rep_before["pending_approvals"] if a["airport"] == "SIN"}
    cmb_vop_cp_before = {v["checkpoint_id"] for v in rep_before["pending_verifications"] if v["airport"] == "CMB"}

    # Move the independently prohibited checked spare battery; verification remains.
    plan = solve_minimal_packing_fix(conn, "itin_oblig_keep", "trav_oblig_keep", max_depth=1, allow_drop=False, apply=True)
    assert plan["applied"] is True

    rep_after = check_itinerary_compliance(conn, "itin_oblig_keep", "trav_oblig_keep")
    sin_med_cp_after = {a["checkpoint_id"] for a in rep_after["pending_approvals"] if a["airport"] == "SIN"}
    cmb_vop_cp_after = {v["checkpoint_id"] for v in rep_after["pending_verifications"] if v["airport"] == "CMB"}
    assert sin_med_cp_before == sin_med_cp_after
    assert cmb_vop_cp_before == cmb_vop_cp_after


def test_claim_checker_five_adversarial_counterexamples(work_conn: tuple[Any, Path]) -> None:
    conn, _ = work_conn

    # 1. Two pending verifications (SIN unknown recheck + CMB missing primary_excerpt)
    two_vop_report = {
        "overall_action": "VERIFY_OFFICIAL_PORTAL",
        "decisions": [
            {
                "decision_id": "cp:leg1:SIN:transit_fact_missing:all:transit:none:checked",
                "checkpoint_id": "cp:leg1:SIN:transit_fact_missing:all",
                "airport": "SIN",
                "enforces_scope": "all",
                "action": "VERIFY_OFFICIAL_PORTAL",
                "rule_id": None,
            },
            {
                "decision_id": "cp:leg2:CMB:destination_customs:customs_landside:pu_med:med_tramadol:carry_on",
                "checkpoint_id": "cp:leg2:CMB:destination_customs:customs_landside",
                "airport": "CMB",
                "enforces_scope": "customs_landside",
                "action": "VERIFY_OFFICIAL_PORTAL",
                "rule_id": None,
            },
        ],
    }
    res_two = verify_agent_claims(
        conn,
        "Please verify your transit details at SIN official portal.",
        two_vop_report,
    )
    assert not res_two["passed"]
    assert any(i["type"] == "missing_verification_checkpoint" and "CMB" in i["airports"] for i in res_two["issues"])

    # 2. Two scopes at the same airport (SIN security_airside vs SIN customs_landside)
    two_scope_report = {
        "overall_action": "VERIFY_OFFICIAL_PORTAL",
        "decisions": [
            {
                "decision_id": "cp:leg1:SIN:transit_security:security_airside:pu1:item1:carry_on",
                "checkpoint_id": "cp:leg1:SIN:transit_security:security_airside",
                "airport": "SIN",
                "enforces_scope": "security_airside",
                "action": "VERIFY_OFFICIAL_PORTAL",
                "rule_id": None,
            },
            {
                "decision_id": "cp:leg1:SIN:transit_customs:customs_landside:pu1:item1:carry_on",
                "checkpoint_id": "cp:leg1:SIN:transit_customs:customs_landside",
                "airport": "SIN",
                "enforces_scope": "customs_landside",
                "action": "VERIFY_OFFICIAL_PORTAL",
                "rule_id": None,
            },
        ],
    }
    res_scope = verify_agent_claims(
        conn,
        "Please verify SIN official portal before departure.",
        two_scope_report,
    )
    assert not res_scope["passed"]
    assert any(i["type"] == "missing_verification_scope_distinction" for i in res_scope["issues"])

    # 3. Out-of-scope rule citation
    res_oos = verify_agent_claims(
        conn,
        "Your item is governed by uk_med_carry_le_90d.",
        {"overall_action": "allow", "decisions": [{"rule_id": "iata_li_carry_0_100", "action": "allow"}]},
    )
    assert not res_oos["passed"]
    assert any(i["type"] == "out_of_scope_rule_citation" for i in res_oos["issues"])

    # 4. Empty report citation
    res_empty = verify_agent_claims(
        conn,
        "Under iata_li_carry_0_100, this 120ml liquid is banned.",
        {"overall_action": "allow", "decisions": []},
    )
    assert not res_empty["passed"]
    issue_types = {i["type"] for i in res_empty["issues"]}
    assert "out_of_scope_rule_citation" in issue_types
    assert "verdict_mismatch" in issue_types
    assert "numeric_mismatch" in issue_types

    # 5. Airport code hidden inside normal English words ('single', 'since', 'business' contain 'SIN')
    sin_only_report = {
        "overall_action": "VERIFY_OFFICIAL_PORTAL",
        "decisions": [
            {
                "decision_id": "cp:leg1:SIN:transit_fact_missing:all:transit:none:checked",
                "checkpoint_id": "cp:leg1:SIN:transit_fact_missing:all",
                "airport": "SIN",
                "enforces_scope": "all",
                "action": "VERIFY_OFFICIAL_PORTAL",
                "rule_id": None,
            }
        ],
    }
    res_substr = verify_agent_claims(
        conn,
        "Please verify every single business rule on the official portal since rules vary.",
        sin_only_report,
    )
    assert not res_substr["passed"]
    assert any(i["type"] == "missing_verification_checkpoint" and "SIN" in i["airports"] for i in res_substr["issues"])


def test_solver_dual_plans_and_stale_plan_refusal(work_conn: tuple[Any, Path]) -> None:
    conn, _ = work_conn
    setup_trip_baggage(
        conn,
        itinerary={
            "id": "itin_plan_test",
            "name": "PEK -> SIN",
            "legs": [{"leg_order": 1, "flight_no": "CA975", "origin": "PEK", "destination": "SIN", "airline": "CA"}],
        },
        traveler={"id": "trav_plan_test", "name": "Plan Tester"},
        bags=[
            {"id": "bag_pt_co", "bag_type": "carry_on"},
            {"id": "bag_pt_ch", "bag_type": "checked"},
        ],
        items=[
            {"packed_unit_id": "pu_pt_pb200", "bag_id": "bag_pt_co", "item_id": "pb_20000mah_65w", "qty": 1, "unit_value": 200.0},
        ],
    )
    preview = solve_minimal_packing_fix(conn, "itin_plan_test", "trav_plan_test", max_depth=2, allow_drop=True, apply=False)
    option_ids = {o["option_id"] for o in preview["plan_options"]}
    assert "keep_all_items" in option_ids
    assert "allow_drop_items" in option_ids
    assert preview["simulation_verification"]["search_scope"]["exhaustive_within_bound"] is True

    # Mutate bag after preview -> stale plan must be refused with explicit diff
    conn.execute(
        "MATCH (b:TravelerBag {id: 'bag_pt_co'}), (i:Item {id: 'power_bank_10000'}) "
        "CREATE (u:PackedUnit {id: 'pu_pt_extra', qty: 1, unit_value: 50.0}) "
        "CREATE (b)-[:HOLDS]->(u)-[:INSTANCE_OF]->(i)"
    )
    stale_res = solve_minimal_packing_fix(
        conn,
        "itin_plan_test",
        "trav_plan_test",
        max_depth=2,
        allow_drop=True,
        apply=True,
        expected_state_digest=preview["plan_precondition"]["state_digest"],
        expected_state_snapshot=preview["plan_precondition"],
    )
    assert stale_res["stale_plan"] is True
    assert stale_res["applied"] is False
    assert any("power_bank_10000" in c for c in stale_res["state_changes"]["changes"])


def test_cross_runtime_parity_python_mcp_wasm(work_conn: tuple[Any, Path]) -> None:
    conn, db_copy = work_conn
    payload = {
        "itinerary": {
            "id": "itin_parity_fixed",
            "name": "PEK -> SIN (landside, recheck=true) -> LHR",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CA975",
                    "origin": "PEK",
                    "destination": "SIN",
                    "airline": "CA",
                    "transit_to_next": {"mode": "landside", "recheck_baggage": True, "traveler_enters_country": True, "medication_enters_country": True},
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
        "traveler": {"id": "trav_parity_fixed", "name": "Parity Tester"},
        "bags": [
            {"id": "bag_par_co", "bag_type": "carry_on"},
            {"id": "bag_par_ch", "bag_type": "checked"},
        ],
        "items": [
            {"packed_unit_id": "pu_par_drone", "bag_id": "bag_par_ch", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
            {"packed_unit_id": "pu_par_liq", "bag_id": "bag_par_co", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
            {"packed_unit_id": "pu_par_med", "bag_id": "bag_par_co", "item_id": "med_tramadol", "qty": 1, "unit_value": 14.0},
        ],
    }
    py_rep = check_itinerary_compliance(conn, "itin_parity_fixed", "trav_parity_fixed", trip_payload=payload)
    py_sigs = sorted(
        (d["decision_id"], d["checkpoint_id"], d["action"], d["rule_id"], d["evidence_id"])
        for d in py_rep["decisions"]
    )
    conn.close()

    # MCP server parity (compact=False)
    mcp = create_server(db_path=db_copy, hybrid=False)
    tool_fn = mcp._tool_manager._tools["check_itinerary_compliance"].fn
    mcp_rep = tool_fn(itinerary_id="itin_parity_fixed", traveler_id="trav_parity_fixed", compact=False)
    mcp_sigs = sorted(
        (d["decision_id"], d["checkpoint_id"], d["action"], d["rule_id"], d["evidence_id"])
        for d in mcp_rep["decisions"]
    )
    assert py_sigs == mcp_sigs

    # WASM parity via node using exact same payload IDs
    node_script = (
        "import fs from 'node:fs'; "
        "import init, { RelateDb } from './web/vendor/relate-wasm/relate.js'; "
        "import { checkItineraryCompliance } from './web/engine.js'; "
        "const wasmBytes = fs.readFileSync('./web/vendor/relate-wasm/relate_bg.wasm'); "
        "await init({ module_or_path: wasmBytes }); "
        "const queries = JSON.parse(fs.readFileSync('./src/engine/queries.json', 'utf8')); "
        "const db = new RelateDb(); "
        "const seedCypher = fs.readFileSync('./web/seed/packsafe.seed.cypher', 'utf8'); "
        "const exec = (c, p=null) => { const r = JSON.parse(db.execute(c, p ? JSON.stringify(p) : null)); if (r.error) throw new Error(r.error); return r; }; "
        "for (const stmt of seedCypher.split(/;\\s*\\n/).map(s => s.trim()).filter(Boolean)) { exec(stmt); } "
        f"const p = {json.dumps(payload)}; "
        "exec(queries.upsert_itinerary_and_traveler, { itinerary_id: p.itinerary.id, itinerary_name: p.itinerary.name, traveler_id: p.traveler.id, traveler_name: p.traveler.name, residency_status: null, prescription_origin: null }); "
        "for (let i = 0; i < p.itinerary.legs.length; i++) { "
        "  const l = p.itinerary.legs[i]; const lid = `${p.itinerary.id}_leg_${l.leg_order}`; "
        "  exec(queries.create_flight_leg, { itinerary_id: p.itinerary.id, leg_id: lid, leg_order: l.leg_order, flight_no: l.flight_no, origin: l.origin, destination: l.destination, airline: l.airline }); "
        "  if (i > 0) { const pl = p.itinerary.legs[i-1]; const t = pl.transit_to_next; exec(queries.create_transit, { from_leg_id: `${p.itinerary.id}_leg_${pl.leg_order}`, to_leg_id: lid, transit_id: `${p.itinerary.id}_tr_${pl.leg_order}`, mode: t.mode, recheck_baggage: t.recheck_baggage, recheck_unknown: false, traveler_enters_country: null, medication_enters_country: null }); } "
        "} "
        "for (const b of p.bags) { exec(queries.create_bag, { traveler_id: p.traveler.id, bag_id: b.id, bag_type: b.bag_type }); } "
        "for (const it of p.items) { exec(queries.create_packed_unit_item, { bag_id: it.bag_id, packed_unit_id: it.packed_unit_id, item_id: it.item_id, qty: it.qty, unit_value: it.unit_value ?? null, drug_schedule: it.drug_schedule ?? null, prescription_origin: it.prescription_origin ?? null, supply_start_date: it.supply_start_date ?? null, supply_end_date: it.supply_end_date ?? null, substance_class: it.substance_class ?? null }); } "
        "const rep = checkItineraryCompliance(exec, queries, 'itin_parity_fixed', 'trav_parity_fixed'); "
        "console.log(JSON.stringify(rep.decisions.map(d => [d.decision_id, d.checkpoint_id, d.action, d.rule_id, d.evidence_id]).sort()));"
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        check=True,
    )
    wasm_sigs = [tuple(x) for x in json.loads(proc.stdout.strip())]
    assert py_sigs == wasm_sigs


def test_seed_cypher_and_rl_rule_evidence_parity() -> None:
    conn = open_store(SEED_DB, read_only=True)
    try:
        rl_rules = list(conn.execute("MATCH (r:RuleTier) RETURN count(r) AS c"))[0]["c"]
        rl_evs = list(conn.execute("MATCH (e:Evidence) RETURN count(e) AS c"))[0]["c"]
    finally:
        conn.close()
    seed_cypher = Path("web/seed/packsafe.seed.cypher").read_text(encoding="utf-8")
    cy_rules = len(re.findall(r":RuleTier\b", seed_cypher))
    cy_evs = len(re.findall(r":Evidence\b", seed_cypher))
    assert cy_rules == rl_rules, f"RuleTier count mismatch: cypher={cy_rules}, rl={rl_rules}"
    assert cy_evs == rl_evs, f"Evidence count mismatch: cypher={cy_evs}, rl={rl_evs}"


def test_holdout_split_denominators_and_counterfactuals() -> None:
    res = evaluate_holdout(SEED_DB, write_doc=False)
    p = res["arms"]["packsafe_graph_engine"]
    assert p["exact_match"] == "8/8"
    # Legacy expectations include a missing Singapore classification and rule
    # IDs superseded by subtype-specific evidence; disclose rather than rewrite them.
    assert p["per_checkpoint_accuracy"] == "7/10"
    assert p["fix_executed_cleanly"] == "1/2"
    assert p["proper_stop"] == "1/1"
    assert res["arms"]["strong_same_evidence_baseline"]["fix_executed_cleanly"] == "N/A"
    assert all(cf["passed"] for cf in res["counterfactual_pairs"])


def test_cli_replay_anonymous_bundle(tmp_path: Path) -> None:
    import sys

    bundle = {
        "itinerary": {
            "id": "itin_cli_replay",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "CA975",
                    "origin": "PEK",
                    "destination": "SIN",
                    "airline": "CA",
                    "transit_to_next": {"mode": "landside", "recheck_baggage": True, "traveler_enters_country": True, "medication_enters_country": True},
                },
                {
                    "leg_order": 2,
                    "flight_no": "SQ322",
                    "origin": "SIN",
                    "destination": "LHR",
                    "airline": "SQ",
                    "transit_to_next": None,
                },
            ],
        },
        "bags": [
            {"id": "bag_rep_co", "bag_type": "carry_on"},
            {"id": "bag_rep_ch", "bag_type": "checked"},
        ],
        "items": [
            {"packed_unit_id": "pu_rep_liq", "bag_id": "bag_rep_co", "item_id": "shampoo_120ml", "qty": 1, "unit_value": 120.0},
            {"packed_unit_id": "pu_rep_battery", "bag_id": "bag_rep_ch", "item_id": "spare_drone_bat_77wh", "qty": 1, "unit_value": 77.0},
            {"packed_unit_id": "pu_rep_med", "bag_id": "bag_rep_co", "item_id": "controlled_painkiller", "qty": 1, "substance_class": "controlled_psychotropic"},
        ],
        "trip_date": "2026-12-10",
    }
    bundle_path = tmp_path / "replay_bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "src.cli", "replay", "--db", str(SEED_DB), "--input", str(bundle_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    rep = json.loads(proc.stdout)
    assert rep["overall_action"] == "ban"
    assert len(rep["pending_approvals"]) >= 1
    assert any(d["checkpoint_id"] for d in rep["decisions"])


def test_wasm_compact_and_claim_checker_counterexamples() -> None:
    node_script = (
        "import fs from 'node:fs'; "
        "import init, { RelateDb } from './web/vendor/relate-wasm/relate.js'; "
        "import { compactComplianceReport, verifyAgentClaims } from './web/engine.js'; "
        "const wasmBytes = fs.readFileSync('./web/vendor/relate-wasm/relate_bg.wasm'); "
        "await init({ module_or_path: wasmBytes }); "
        "const db = new RelateDb(); "
        "const seedCypher = fs.readFileSync('./web/seed/packsafe.seed.cypher', 'utf8'); "
        "const exec = (c, p=null) => { const r = JSON.parse(db.execute(c, p ? JSON.stringify(p) : null)); if (r.error) throw new Error(r.error); return r; }; "
        "for (const stmt of seedCypher.split(/;\\s*\\n/).map(s => s.trim()).filter(Boolean)) { exec(stmt); } "
        "const compact = compactComplianceReport({ itinerary_id: 'i1', traveler_id: 't1', overall_action: 'ban', pending_approvals: [{checkpoint_id:'cp1'}], pending_verifications: [{checkpoint_id:'cp2'}], unresolved_obligations: [{checkpoint_id:'cp1'}], decisions: [{ decision_id: 'd1', checkpoint_id: 'cp1', action: 'ban', rule_id: 'iata_lag_carry_gt_100', evidence_id: 'ev_1', selection_reason: 'matched', triggered_facts: {leg_order:1} }] }); "
        "const c1 = verifyAgentClaims(exec, 'Verify SIN portal.', { overall_action: 'VERIFY_OFFICIAL_PORTAL', decisions: [{ checkpoint_id: 'cp:leg1:SIN:t:all', airport: 'SIN', enforces_scope: 'all', action: 'VERIFY_OFFICIAL_PORTAL' }, { checkpoint_id: 'cp:leg2:CMB:d:customs_landside', airport: 'CMB', enforces_scope: 'customs_landside', action: 'VERIFY_OFFICIAL_PORTAL' }] }); "
        "const c2 = verifyAgentClaims(exec, 'Verify SIN portal.', { overall_action: 'VERIFY_OFFICIAL_PORTAL', decisions: [{ checkpoint_id: 'cp:leg1:SIN:sec:security_airside', airport: 'SIN', enforces_scope: 'security_airside', action: 'VERIFY_OFFICIAL_PORTAL' }, { checkpoint_id: 'cp:leg1:SIN:cust:customs_landside', airport: 'SIN', enforces_scope: 'customs_landside', action: 'VERIFY_OFFICIAL_PORTAL' }] }); "
        "const c3 = verifyAgentClaims(exec, 'Governed by uk_med_carry_le_90d.', { overall_action: 'allow', decisions: [{ rule_id: 'iata_li_carry_0_100', action: 'allow' }] }); "
        "const c4 = verifyAgentClaims(exec, 'Under iata_li_carry_0_100 this is banned.', { overall_action: 'allow', decisions: [] }); "
        "const c5 = verifyAgentClaims(exec, 'Verify every single business rule since rules vary.', { overall_action: 'VERIFY_OFFICIAL_PORTAL', decisions: [{ checkpoint_id: 'cp:leg1:SIN:t:all', airport: 'SIN', enforces_scope: 'all', action: 'VERIFY_OFFICIAL_PORTAL' }] }); "
        "const c6 = verifyAgentClaims(exec, 'Verify SIN security before departure.', { overall_action: 'VERIFY_OFFICIAL_PORTAL', decisions: [{ checkpoint_id: 'cp:leg1:SIN:transit_security:security_airside', checkpoint_type: 'transit_security', airport: 'SIN', enforces_scope: 'security_airside', action: 'VERIFY_OFFICIAL_PORTAL' }, { checkpoint_id: 'cp:leg2:SIN:origin_security:security_airside', checkpoint_type: 'origin_security', airport: 'SIN', enforces_scope: 'security_airside', action: 'VERIFY_OFFICIAL_PORTAL' }] }); "
        "console.log(JSON.stringify({ compact, passes: [c1.passed, c2.passed, c3.passed, c4.passed, c5.passed, c6.passed] }));"
    )
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip())
    assert out["passes"] == [False, False, False, False, False, False]
    dec = out["compact"]["decisions"][0]
    assert dec["decision_id"] == "d1"
    assert dec["checkpoint_id"] == "cp1"
    assert dec["evidence_id"] == "ev_1"
    assert len(out["compact"]["pending_approvals"]) == 1
    assert len(out["compact"]["pending_verifications"]) == 1
    assert len(out["compact"]["unresolved_obligations"]) == 1
