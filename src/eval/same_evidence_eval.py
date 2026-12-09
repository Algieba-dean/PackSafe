"""Same-Evidence Controlled Comparison & 8-Case Holdout Evaluation.

Compares three arms using the exact same scorer and clear-denominator metrics:
1. Single-Hop Ablation (ignores transit recheck_baggage, IN_BLOC, SUB_UNIT_OF, provenance tiers)
2. Strong Same-Evidence Baseline (reads all legs, jurisdiction mapping, component table, and primary_excerpt vs baseline_template tiers, but lacks stateful SUB_UNIT_OF subtraction & transaction-rollback solver)
3. PackSafe Relate Graph Engine + Bounded Rollback Solver
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from src.engine import (
    apply_split_pack,
    check_itinerary_compliance,
    open_store,
    setup_trip_baggage,
    solve_minimal_packing_fix,
)
from src.eval.real_world_12 import run_raw_cypher_baseline

HOLDOUT_PATH = Path("data/holdout_8.json")

_RANK = {
    "allow": 1,
    "airline_approval": 2,
    "pre_approval_required": 3,
    "VERIFY_OFFICIAL_PORTAL": 4,
    "ban": 5,
}


def _run_strong_same_evidence_baseline(conn: Any, case: dict[str, Any]) -> dict[str, Any]:
    """Arm 2: Strong same-evidence baseline reading all legs, components, and provenance tiers, without rollback solver or SUB_UNIT_OF state."""
    legs = case["itinerary"]["legs"]
    bag_types = {b["id"]: b["bag_type"] for b in case["bags"]}

    # Check missing transit facts first
    actions: list[str] = []
    matched_rules: set[str] = set()
    for leg in legs[:-1]:
        tr = leg.get("transit_to_next") or {}
        if tr.get("mode") in (None, "", "unknown") or tr.get("recheck_baggage") is None:
            actions.append("VERIFY_OFFICIAL_PORTAL")

    for it in case["items"]:
        pl = bag_types[it["bag_id"]]
        iid = it["item_id"]
        val = it.get("unit_value")

        # Direct item or component categories (static catalog read, no SUB_UNIT_OF subtraction)
        cat_rows = list(
            conn.execute(
                "MATCH (i:Item {id: $iid}) "
                "OPTIONAL MATCH (i)-[:TRIGGERS_CATEGORY]->(drc:RegCategory) "
                "OPTIONAL MATCH (i)-[rel:CONTAINS_COMPONENT]->(c:Component)-[:TRIGGERS_CATEGORY]->(crc:RegCategory) "
                "RETURN COALESCE(crc.code, drc.code) AS rc, COALESCE(rel.unit_value, $val) AS eff_val",
                {"iid": iid, "val": val},
            )
        )
        for cr in cat_rows:
            rc = cr.get("rc")
            eff_val = cr.get("eff_val")
            if not rc:
                continue
            for idx, leg in enumerate(legs):
                scopes = ["security_airside", "all"]
                if idx == len(legs) - 1 or (leg.get("transit_to_next") or {}).get("mode") == "landside":
                    scopes.append("customs_landside")
                ap_codes = [leg["origin"], leg["destination"]]
                al_code = leg["airline"]
                rows = list(
                    conn.execute(
                        "MATCH (j:Jurisdiction)-[e:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(rc:RegCategory {code: $rc}) "
                        "MATCH (r)-[:BACKED_BY]->(ev:Evidence) "
                        "WHERE r.placement = $pl AND r.verified = true AND ev.provenance_tier IN ['primary_excerpt', 'verified_exception'] "
                        "  AND e.scope IN $scopes "
                        "  AND (j.code IN $aps OR j.code = $al OR j.code = 'IATA' OR "
                        "       ANY(ap IN $aps WHERE (:Airport {code: ap})-[:IN_COUNTRY|IN_BLOC*1..2]->(j)) OR "
                        "       (:Airline {code: $al})-[:FOLLOWS_BASELINE*1..2]->(j)) "
                        "  AND (r.is_catch_all = true OR ($val IS NOT NULL AND (r.min_val IS NULL OR $val > r.min_val) AND (r.max_val IS NULL OR $val <= r.max_val))) "
                        "RETURN r.id AS rule_id, r.action AS action",
                        {"rc": rc, "pl": pl, "scopes": scopes, "aps": ap_codes, "al": al_code, "val": eff_val},
                    )
                )
                if not rows and rc == "controlled_medication" and "customs_landside" in scopes:
                    actions.append("VERIFY_OFFICIAL_PORTAL")
                for r in rows:
                    actions.append(str(r["action"]))
                    matched_rules.add(str(r["rule_id"]))

    overall = max(actions, key=lambda a: _RANK.get(a, 0)) if actions else "allow"
    return {
        "overall_action": overall,
        "matched_rule_ids": sorted(matched_rules),
        "can_execute_fix": False,
    }


def _score_arm_case(
    case: dict[str, Any],
    *,
    predicted_overall: str,
    matched_rules: set[str],
    fix_executed_cleanly: bool | None = None,
    post_fix_new_conflicts: bool = False,
) -> dict[str, Any]:
    exp = case["expected_overall_action"]
    false_allow = predicted_overall == "allow" and exp in ("ban", "pre_approval_required", "airline_approval", "VERIFY_OFFICIAL_PORTAL")
    false_ban = predicted_overall == "ban" and exp != "ban"
    proper_abstain = (predicted_overall == "VERIFY_OFFICIAL_PORTAL") if case.get("expect_abstain") else None
    expected_rids = set(case.get("expected_checkpoint_rule_ids", []))
    checkpoint_evidence_match = expected_rids.issubset(matched_rules)
    return {
        "case_id": case["id"],
        "expected": exp,
        "predicted": predicted_overall,
        "exact_match": predicted_overall == exp,
        "false_allow": false_allow,
        "false_ban": false_ban,
        "proper_abstain": proper_abstain,
        "checkpoint_evidence_match": checkpoint_evidence_match,
        "fix_executed_cleanly": fix_executed_cleanly,
        "post_fix_new_conflicts": post_fix_new_conflicts,
    }


def evaluate_holdout(
    seed_db: Path = Path("store/packsafe.seed.rl"),
    *,
    write_doc: bool = False,
) -> dict[str, Any]:
    cases = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))["cases"]
    with tempfile.TemporaryDirectory() as tmp:
        work_db = Path(tmp) / "holdout.work.rl"
        shutil.copy2(seed_db, work_db)
        conn = open_store(work_db)
        try:
            arm1_rows, arm2_rows, arm3_rows = [], [], []
            for case in cases:
                # Setup trip once for graph queries
                setup_trip_baggage(
                    conn,
                    itinerary=case["itinerary"],
                    traveler=case["traveler"],
                    bags=case["bags"],
                    items=case["items"],
                )

                # Arm 1: Single-hop ablation
                raw_act, _ = run_raw_cypher_baseline(conn, case)
                arm1_rows.append(
                    _score_arm_case(
                        case,
                        predicted_overall=raw_act,
                        matched_rules=set(),
                        fix_executed_cleanly=False if case.get("run_solver") else None,
                    )
                )

                # Arm 2: Strong same-evidence baseline
                strong_res = _run_strong_same_evidence_baseline(conn, case)
                arm2_rows.append(
                    _score_arm_case(
                        case,
                        predicted_overall=strong_res["overall_action"],
                        matched_rules=set(strong_res["matched_rule_ids"]),
                        fix_executed_cleanly=False if case.get("run_solver") else None,
                    )
                )

                # Arm 3: PackSafe Graph Engine
                rep = check_itinerary_compliance(conn, case["itinerary"]["id"], case["traveler"]["id"])
                matched_rids = {str(d["rule_id"]) for d in rep.get("decisions", []) if d.get("rule_id")}
                fix_ok: bool | None = None
                new_conflicts = False

                if case.get("partial_split_action"):
                    act = case["partial_split_action"]
                    apply_split_pack(
                        conn,
                        mode=act["mode"],
                        packed_unit_id=act["packed_unit_id"],
                        target_bag_id=act["target_bag_id"],
                        component_id=act.get("component_id"),
                        split_qty=act.get("split_qty"),
                    )
                    rep_after = check_itinerary_compliance(conn, case["itinerary"]["id"], case["traveler"]["id"])
                    fix_ok = rep_after["overall_action"] == case["expected_after_partial_action"]
                elif case.get("run_solver"):
                    plan = solve_minimal_packing_fix(
                        conn,
                        case["itinerary"]["id"],
                        case["traveler"]["id"],
                        max_depth=2,
                        allow_drop=bool(case.get("allow_drop", True)),
                        apply=True,
                    )
                    rep_after = check_itinerary_compliance(conn, case["itinerary"]["id"], case["traveler"]["id"])
                    new_conflicts = len(rep_after.get("bag_constraint_violations", [])) > 0 or len(rep_after.get("requires_violations", [])) > 0
                    fix_ok = (
                        rep_after["overall_action"] == case["expected_after_fix_action"]
                        and plan.get("resolution_status") == case["expected_resolution_status"]
                        and not new_conflicts
                    )

                arm3_rows.append(
                    _score_arm_case(
                        case,
                        predicted_overall=rep["overall_action"],
                        matched_rules=matched_rids,
                        fix_executed_cleanly=fix_ok,
                        post_fix_new_conflicts=new_conflicts,
                    )
                )

            def _agg(rows: list[dict[str, Any]]) -> dict[str, Any]:
                n = len(rows)
                abstain_rows = [r for r in rows if r["proper_abstain"] is not None]
                fix_rows = [r for r in rows if r["fix_executed_cleanly"] is not None]
                return {
                    "total": n,
                    "exact_match": f"{sum(r['exact_match'] for r in rows)}/{n}",
                    "false_allow": f"{sum(r['false_allow'] for r in rows)}/{n}",
                    "false_ban": f"{sum(r['false_ban'] for r in rows)}/{n}",
                    "proper_abstain": f"{sum(bool(r['proper_abstain']) for r in abstain_rows)}/{len(abstain_rows)}",
                    "checkpoint_evidence_match": f"{sum(r['checkpoint_evidence_match'] for r in rows)}/{n}",
                    "fix_executed_cleanly": f"{sum(bool(r['fix_executed_cleanly']) for r in fix_rows)}/{len(fix_rows)}",
                    "post_fix_new_conflicts": f"{sum(r['post_fix_new_conflicts'] for r in fix_rows)}/{len(fix_rows)}",
                }

            report = {
                "holdout_count": len(cases),
                "arms": {
                    "single_hop_ablation": _agg(arm1_rows),
                    "strong_same_evidence_baseline": _agg(arm2_rows),
                    "packsafe_graph_engine": _agg(arm3_rows),
                },
                "details": {"single_hop_ablation": arm1_rows, "strong_same_evidence_baseline": arm2_rows, "packsafe_graph_engine": arm3_rows},
            }
            if write_doc:
                md = [
                    "# PackSafe 8-Case Independent Holdout & Same-Evidence Comparison",
                    "",
                    "Evaluates 4 adversarial categories (`recheck_baggage` toggle pairs, hub/carrier swaps + template stop, twin-device split isolation, and 2-step re-pack / unsolvable >160Wh) using a single scorer over `store/packsafe.seed.rl`.",
                    "",
                    "| Arm | Exact Match | False Allow | False Ban | Proper Abstain | Checkpoint & Evidence Match | Fix Executed Cleanly | Post-Fix New Conflicts |",
                    "|---|---|---|---|---|---|---|---|",
                ]
                labels = {
                    "single_hop_ablation": "1. Single-Hop Ablation",
                    "strong_same_evidence_baseline": "2. Strong Same-Evidence Baseline",
                    "packsafe_graph_engine": "3. PackSafe Relate Graph + Solver",
                }
                for key, label in labels.items():
                    s = report["arms"][key]
                    md.append(
                        f"| **{label}** | {s['exact_match']} | {s['false_allow']} | {s['false_ban']} | "
                        f"{s['proper_abstain']} | {s['checkpoint_evidence_match']} | {s['fix_executed_cleanly']} | {s['post_fix_new_conflicts']} |"
                    )
                md.extend(
                    [
                        "",
                        "## Honest Failure & Boundary Disclosure",
                        "- **Single-Hop Ablation**: Misses intermediate `Transit` checkpoints, `IN_BLOC`, and `SUB_UNIT_OF` component rules.",
                        "- **Strong Same-Evidence Baseline**: Reads all legs, components, and `primary_excerpt` tiers, so it improves over single-hop on static checks, but cannot execute stateful `SUB_UNIT_OF` splits (`ho_05`) or transaction-verified 2-step re-packing (`ho_06`) and lacks per-checkpoint airside vs. landside `recheck_baggage` isolation (`ho_01`).",
                        "- **PackSafe Graph Engine**: Explicitly stops at `VERIFY_OFFICIAL_PORTAL` on `ho_04` (Sri Lanka customs lacks `primary_excerpt`) and `ho_08` (unknown `recheck_baggage`), and returns `no_reliable_plan` on `ho_07` (`200Wh > 160Wh` with `allow_drop=false`).",
                    ]
                )
                Path("docs/holdout_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
            return report
        finally:
            conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PackSafe 8-case holdout & same-evidence comparison")
    parser.add_argument("--db", default="store/packsafe.seed.rl")
    parser.add_argument("--write-doc", action="store_true")
    args = parser.parse_args()
    res = evaluate_holdout(Path(args.db), write_doc=args.write_doc)
    print(json.dumps(res["arms"], indent=2))


if __name__ == "__main__":
    main()
