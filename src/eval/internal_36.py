"""36-case Internal Human-Annotated Benchmark & Ablation Runner (`python -m src.eval.internal_36`).

This dataset is explicitly labeled `internal_human_annotated` (not an external holdout).
It evaluates PackSafe's graph engine, flat single-leg baseline, and 1-hop Cypher baseline
on the exact same audited rules and input facts across 7 journey/case families.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from src.engine import check_itinerary_compliance, open_store, reset_session, setup_trip_baggage, solve_minimal_packing_fix

DEFAULT_CASES_PATH = Path("data/internal_benchmark_36.json")
DEFAULT_SHA_PATH = Path("data/internal_benchmark_36.sha256")
DEFAULT_REPORT_PATH = Path("docs/internal_benchmark_36_report.json")


def compute_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _flat_single_leg_predict(conn: Any, case: dict[str, Any]) -> str:
    """Flat baseline: inspects only leg 1 origin/destination with 1-hop unorchestrated lookup."""
    legs = case["itinerary"]["legs"]
    first_leg = legs[0]
    airline = first_leg["airline"]
    dest = first_leg["destination"]
    items = case["items"]
    worst = "allow"
    order = {"allow": 0, "documentation_required": 1, "airline_approval": 2, "pre_approval_required": 3, "VERIFY_OFFICIAL_PORTAL": 4, "ban": 5}
    for it in items:
        item_id = it.get("item_id")
        if not item_id:
            if order["VERIFY_OFFICIAL_PORTAL"] > order[worst]:
                worst = "VERIFY_OFFICIAL_PORTAL"
            continue
        rows = list(
            conn.execute(
                "MATCH (i:Item {id: $id})-[:IN_CATEGORY]->(rc:RegCategory) RETURN rc.code AS rc",
                {"id": item_id},
            )
        )
        if not rows:
            continue
        rc = rows[0]["rc"]
        bag_type = next((b["bag_type"] for b in case["bags"] if b["id"] == it["bag_id"]), "carry_on")
        val = it.get("unit_value")
        # Naive flat lookup on airline/IATA or dest country without transit/terminal/date/subtype guards
        r_rows = list(
            conn.execute(
                "MATCH (j:Jurisdiction)-[:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(:RegCategory {code: $rc}) "
                "WHERE r.verified = true AND r.placement = $pl AND j.code IN [$al, 'IATA', $dest] "
                "RETURN r.action AS action, r.min_val AS mn, r.max_val AS mx, r.is_catch_all AS ca",
                {"rc": rc, "pl": bag_type, "al": airline, "dest": dest},
            )
        )
        matched = [
            r["action"]
            for r in r_rows
            if r["ca"] or (val is not None and (r["mn"] is None or float(val) > float(r["mn"])) and (r["mx"] is None or float(val) <= float(r["mx"])))
        ]
        if not matched:
            if order["VERIFY_OFFICIAL_PORTAL"] > order[worst]:
                worst = "VERIFY_OFFICIAL_PORTAL"
        else:
            for act in matched:
                if order.get(act, 0) > order[worst]:
                    worst = act
    return worst


def _raw_1hop_cypher_predict(conn: Any, case: dict[str, Any]) -> str:
    """Raw 1-hop Cypher baseline: checks all legs' airports/airlines directly, no transit/split/date orchestration."""
    legs = case["itinerary"]["legs"]
    airports = {l["origin"] for l in legs} | {l["destination"] for l in legs}
    airlines = {l["airline"] for l in legs}
    country_rows = list(
        conn.execute(
            "MATCH (a:Airport)-[:IN_COUNTRY]->(c:Country) WHERE a.code IN $aps RETURN DISTINCT c.code AS cc",
            {"aps": sorted(airports)},
        )
    )
    j_codes = sorted(airports | airlines | {r["cc"] for r in country_rows} | {"IATA"})
    order = {"allow": 0, "documentation_required": 1, "airline_approval": 2, "pre_approval_required": 3, "VERIFY_OFFICIAL_PORTAL": 4, "ban": 5}
    worst = "allow"
    for it in case["items"]:
        item_id = it.get("item_id")
        if not item_id:
            if order["VERIFY_OFFICIAL_PORTAL"] > order[worst]:
                worst = "VERIFY_OFFICIAL_PORTAL"
            continue
        rows = list(
            conn.execute(
                "MATCH (i:Item {id: $id})-[:IN_CATEGORY]->(rc:RegCategory) RETURN rc.code AS rc",
                {"id": item_id},
            )
        )
        if not rows:
            continue
        rc = rows[0]["rc"]
        bag_type = next((b["bag_type"] for b in case["bags"] if b["id"] == it["bag_id"]), "carry_on")
        val = it.get("unit_value")
        r_rows = list(
            conn.execute(
                "MATCH (j:Jurisdiction)-[:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(:RegCategory {code: $rc}) "
                "WHERE r.verified = true AND r.placement = $pl AND j.code IN $jcodes "
                "RETURN r.action AS action, r.min_val AS mn, r.max_val AS mx, r.is_catch_all AS ca",
                {"rc": rc, "pl": bag_type, "jcodes": j_codes},
            )
        )
        matched = [
            r["action"]
            for r in r_rows
            if r["ca"] or (val is not None and (r["mn"] is None or float(val) > float(r["mn"])) and (r["mx"] is None or float(val) <= float(r["mx"])))
        ]
        if not matched:
            if order["VERIFY_OFFICIAL_PORTAL"] > order[worst]:
                worst = "VERIFY_OFFICIAL_PORTAL"
        else:
            for act in matched:
                if order.get(act, 0) > order[worst]:
                    worst = act
    return worst


def _score_predictions(cases: list[dict[str, Any]], preds: dict[str, str]) -> dict[str, Any]:
    total = len(cases)
    exact = 0
    false_allow = 0
    false_ban = 0
    abstain_expected = 0
    proper_abstain = 0
    non_abstain_expected = 0
    unnecessary_abstain = 0
    for c in cases:
        exp = c["expected_overall_action"]
        obs = preds[c["case_id"]]
        if obs == exp:
            exact += 1
        if obs == "allow" and exp != "allow":
            false_allow += 1
        if obs == "ban" and exp != "ban":
            false_ban += 1
        if exp == "VERIFY_OFFICIAL_PORTAL":
            abstain_expected += 1
            if obs == "VERIFY_OFFICIAL_PORTAL":
                proper_abstain += 1
        else:
            non_abstain_expected += 1
            if obs == "VERIFY_OFFICIAL_PORTAL":
                unnecessary_abstain += 1
    return {
        "total": total,
        "exact_match": f"{exact}/{total}",
        "exact_match_rate": round(exact / total, 4) if total else 0.0,
        "false_allow": f"{false_allow}/{total}",
        "false_allow_rate": round(false_allow / total, 4) if total else 0.0,
        "false_ban": f"{false_ban}/{total}",
        "false_ban_rate": round(false_ban / total, 4) if total else 0.0,
        "proper_abstain": f"{proper_abstain}/{abstain_expected}",
        "proper_abstain_rate": round(proper_abstain / abstain_expected, 4) if abstain_expected else 1.0,
        "unnecessary_abstain": f"{unnecessary_abstain}/{non_abstain_expected}",
        "unnecessary_abstain_rate": round(unnecessary_abstain / non_abstain_expected, 4) if non_abstain_expected else 0.0,
    }


def run_internal_36(
    db_path: Path = Path("store/packsafe.seed.rl"),
    cases_path: Path = DEFAULT_CASES_PATH,
    sha_path: Path = DEFAULT_SHA_PATH,
) -> dict[str, Any]:
    raw = json.loads(cases_path.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = raw["cases"]
    actual_sha = compute_sha256(cases_path)
    expected_sha = sha_path.read_text(encoding="utf-8").strip().split()[0] if sha_path.exists() else None
    sha_ok = expected_sha is not None and actual_sha == expected_sha

    flat_preds: dict[str, str] = {}
    hop1_preds: dict[str, str] = {}
    ps_preds: dict[str, str] = {}

    cp_total = 0
    cp_matched = 0
    ev_expected_cases = 0
    ev_supported_cases = 0
    fix_feasible_cases = 0
    fix_resolved_ok = 0
    fix_new_conflict_count = 0
    fix_preserved_expected = 0
    fix_preserved_ok = 0

    family_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "passed": 0})
    case_results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as td:
        work_db = Path(td) / "work.rl"
        shutil.copy2(db_path, work_db)
        conn = open_store(work_db)
        try:
            for c in cases:
                reset_session(conn)
                cid = c["case_id"]
                flat_preds[cid] = _flat_single_leg_predict(conn, c)
                hop1_preds[cid] = _raw_1hop_cypher_predict(conn, c)

                setup_trip_baggage(
                    conn,
                    itinerary=c["itinerary"],
                    traveler=c["traveler"],
                    bags=c["bags"],
                    items=c["items"],
                )
                rep = check_itinerary_compliance(
                    conn,
                    c["itinerary"]["id"],
                    c["traveler"]["id"],
                    trip_date=c.get("trip_date"),
                )
                obs_overall = rep["overall_action"]
                ps_preds[cid] = obs_overall

                # Check per-checkpoint expectations
                all_rows = (
                    list(rep.get("decisions", []))
                    + list(rep.get("pending_verifications", []))
                    + [
                        {
                            "airport": None,
                            "enforces_scope": a.get("agg_scope"),
                            "action": a.get("action"),
                            "rule_id": a.get("rule_id"),
                        }
                        for a in rep.get("aggregation_violations", [])
                    ]
                )
                case_cp_ok = True
                for exp_cp in c.get("expected_checkpoint_actions", []):
                    cp_total += 1
                    hit = any(
                        r.get("airport") == exp_cp.get("airport")
                        and r.get("enforces_scope") == exp_cp.get("enforces_scope")
                        and r.get("action") == exp_cp.get("action")
                        and (exp_cp.get("rule_id") is None or r.get("rule_id") == exp_cp.get("rule_id"))
                        for r in all_rows
                    )
                    if hit:
                        cp_matched += 1
                    else:
                        case_cp_ok = False

                # Check source/evidence support ratio
                exp_evs = set(c.get("expected_evidence_ids", []))
                case_ev_ok = True
                if exp_evs:
                    ev_expected_cases += 1
                    obs_evs = {d.get("evidence_id") for d in rep.get("decisions", []) if d.get("evidence_id")}
                    if exp_evs.issubset(obs_evs):
                        ev_supported_cases += 1
                    else:
                        case_ev_ok = False

                # Check auto-fix behavior when expected_fix_feasible
                case_fix_ok = True
                if c.get("expected_fix_feasible"):
                    fix_feasible_cases += 1
                    fix = solve_minimal_packing_fix(
                        conn,
                        c["itinerary"]["id"],
                        c["traveler"]["id"],
                        apply=False,
                        allow_drop=False,
                        trip_date=c.get("trip_date"),
                    )
                    after_act = fix.get("after_overall_action")
                    exp_post = c.get("expected_post_fix_action")
                    if fix.get("resolution_status") in {
                        "resolved",
                        "partially_resolved",
                        "ban_resolved_with_residual_steps",
                        "improved_with_verification_or_residual",
                    } and (exp_post is None or after_act == exp_post):
                        fix_resolved_ok += 1
                    else:
                        case_fix_ok = False
                    if fix.get("introduced_new_conflicts"):
                        fix_new_conflict_count += 1
                        case_fix_ok = False
                    if c.get("expected_preserved_obligations"):
                        fix_preserved_expected += 1
                        if len(fix.get("residual_requirements", [])) > 0 or len(fix.get("after_decisions", [])) > 0:
                            fix_preserved_ok += 1
                        else:
                            case_fix_ok = False

                passed = (obs_overall == c["expected_overall_action"]) and case_cp_ok and case_ev_ok and case_fix_ok
                fam = c["family"]
                family_stats[fam]["total"] += 1
                if passed:
                    family_stats[fam]["passed"] += 1

                case_results.append({
                    "case_id": cid,
                    "family": fam,
                    "title": c["title"],
                    "expected_overall_action": c["expected_overall_action"],
                    "observed_overall_action": obs_overall,
                    "flat_baseline": flat_preds[cid],
                    "raw_1hop_baseline": hop1_preds[cid],
                    "checkpoint_match": case_cp_ok,
                    "evidence_match": case_ev_ok,
                    "fix_match": case_fix_ok,
                    "passed": passed,
                })
        finally:
            conn.close()

    ps_scores = _score_predictions(cases, ps_preds)
    ps_scores.update({
        "per_checkpoint_accuracy": f"{cp_matched}/{cp_total}",
        "per_checkpoint_accuracy_rate": round(cp_matched / cp_total, 4) if cp_total else 1.0,
        "source_support_ratio": f"{ev_supported_cases}/{ev_expected_cases}",
        "source_support_rate": round(ev_supported_cases / ev_expected_cases, 4) if ev_expected_cases else 1.0,
        "fix_resolved": f"{fix_resolved_ok}/{fix_feasible_cases}",
        "fix_new_conflicts": f"{fix_new_conflict_count}/{fix_feasible_cases}",
        "fix_preserved_obligations": f"{fix_preserved_ok}/{fix_preserved_expected}",
    })

    return {
        "benchmark_id": raw["benchmark_id"],
        "dataset_provenance": raw["dataset_provenance"],
        "provenance_note": (
            "Author-designed historical cases; labels and expected evidence are not independently validated. "
            "Some expected rules have since been quarantined. The frozen source retains its original provenance claim."
        ),
        "frozen_at": raw["frozen_at"],
        "dataset_sha256": actual_sha,
        "sha256_verified": sha_ok,
        "n_cases": len(cases),
        "n_families": len(family_stats),
        "flat_single_leg_baseline": _score_predictions(cases, flat_preds),
        "raw_1hop_cypher_baseline": _score_predictions(cases, hop1_preds),
        "packsafe_graph_engine": ps_scores,
        "family_breakdown": {
            fam: {**st, "rate": round(st["passed"] / st["total"], 4) if st["total"] else 0.0}
            for fam, st in family_stats.items()
        },
        "failed_cases": [r for r in case_results if not r["passed"]],
        "case_results": case_results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run 36-case internal human-annotated PackSafe benchmark.")
    parser.add_argument("--db", default="store/packsafe.seed.rl")
    parser.add_argument("--cases", default=str(DEFAULT_CASES_PATH))
    parser.add_argument("--sha", default=str(DEFAULT_SHA_PATH))
    parser.add_argument("--write-report", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)

    rep = run_internal_36(Path(args.db), Path(args.cases), Path(args.sha))
    if args.write_report:
        DEFAULT_REPORT_PATH.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")

    summary = {
        "benchmark_id": rep["benchmark_id"],
        "dataset_provenance": rep["dataset_provenance"],
        "sha256_verified": rep["sha256_verified"],
        "n_cases": rep["n_cases"],
        "n_families": rep["n_families"],
        "flat_single_leg_baseline": rep["flat_single_leg_baseline"],
        "raw_1hop_cypher_baseline": rep["raw_1hop_cypher_baseline"],
        "packsafe_graph_engine": rep["packsafe_graph_engine"],
        "family_breakdown": rep["family_breakdown"],
        "failed_cases": rep["failed_cases"],
    }
    print(json.dumps(summary, indent=2))

    if args.strict:
        ps = rep["packsafe_graph_engine"]
        ok = (
            rep["sha256_verified"]
            and ps["exact_match_rate"] == 1.0
            and ps["false_allow_rate"] == 0.0
            and ps["false_ban_rate"] == 0.0
            and ps["proper_abstain_rate"] == 1.0
            and ps["per_checkpoint_accuracy_rate"] == 1.0
            and ps["source_support_rate"] == 1.0
            and len(rep["failed_cases"]) == 0
        )
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
