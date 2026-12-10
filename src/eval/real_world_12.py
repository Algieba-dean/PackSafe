"""12-case real-world public-rule comparison: Offline Baselines vs. PackSafe + Relate Graph Engine.

Evaluates 12 realistic cross-border multi-leg & customs scenarios grounded in public
CAAC, Japan MHLW, EU 2015/1998, UK Home Office, Singapore CAAS, US TSA/FAA, UAE MOHAP,
Australia CASA, Korea MOLIT, Qatar QCAA, and Thailand CAAT rules.

Note: This workspace is offline/keyless. Live LLM API comparisons (Claude/GPT/Gemini)
are NOT fabricated; this script evaluates the 3 deterministic offline arms against
store/packsafe.seed.rl.
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from src.engine import check_itinerary_compliance, open_store, setup_trip_baggage
from src.eval.baseline_vs_graph import FlatKeywordBaselineEngine

REAL_WORLD_PATH = Path("data/real_world_cases.json")


def run_raw_cypher_baseline(conn: Any, case: dict[str, Any]) -> tuple[str, bool]:
    """Arm 2: Raw 1-hop Cypher without transit recheck_baggage, 3-hop IN_BLOC, or SUB_UNIT_OF."""
    legs = case["itinerary"]["legs"]
    dest_ap = legs[-1]["destination"]
    airline = legs[0]["airline"]
    bag_types = {b["id"]: b["bag_type"] for b in case["bags"]}

    actions: list[str] = []
    has_evidence = False
    for it in case["items"]:
        pl = bag_types[it["bag_id"]]
        iid = it["item_id"]
        val = it.get("unit_value")
        # 1-hop only: misses IN_BLOC (EU), misses intermediate landside transit (DXB),
        # and misses composite CONTAINS_COMPONENT / SUB_UNIT_OF (drone battery).
        rows = list(
            conn.execute(
                "MATCH (i:Item {id: $iid})-[:TRIGGERS_CATEGORY]->(rc:RegCategory) "
                "MATCH (j:Jurisdiction)-[e:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(rc) "
                "WHERE r.placement = $pl "
                "  AND (j.code = $al OR j.code = 'IATA' OR (:Airport {code: $dest})-[:IN_COUNTRY]->(j)) "
                "  AND (r.is_catch_all = true OR ($val IS NOT NULL AND (r.min_val IS NULL OR $val > r.min_val) AND (r.max_val IS NULL OR $val <= r.max_val))) "
                "OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence) "
                "RETURN r.action AS action, ev.source_url AS source_url",
                {"iid": iid, "pl": pl, "al": airline, "dest": dest_ap, "val": val},
            )
        )
        if not rows:
            actions.append("allow")
        else:
            for r in rows:
                actions.append(str(r["action"]))
                if r.get("source_url"):
                    has_evidence = True

    order = {"ban": 4, "pre_approval_required": 3, "airline_approval": 2, "allow": 1}
    overall = max(actions, key=lambda a: order.get(a, 0)) if actions else "allow"
    return overall, has_evidence


def evaluate_real_world(
    seed_db: Path = Path("store/packsafe.seed.rl"),
    cases_path: Path = REAL_WORLD_PATH,
) -> dict[str, Any]:
    raw = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = raw["cases"]
    flat_engine = FlatKeywordBaselineEngine()

    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        tmp_db = Path(td) / "rw_eval.rl"
        shutil.copy2(seed_db, tmp_db)
        conn = open_store(tmp_db)
        try:
            for case in cases:
                expected = case["expected_overall_action"]

                # Arm 1: Flat Single-Leg Keyword Baseline
                flat_out = flat_engine.evaluate_case(case)
                order = {"VERIFY_OFFICIAL_PORTAL": 5, "ban": 4, "pre_approval_required": 3, "airline_approval": 2, "allow": 1}
                flat_actions = [d["action"] for d in flat_out["decisions"]]
                flat_act = max(flat_actions, key=lambda a: order.get(a, 0)) if flat_actions else "allow"
                flat_ok = flat_act == expected
                flat_ev = False

                # Arm 2: Raw 1-Hop Cypher Baseline
                raw_act, raw_ev = run_raw_cypher_baseline(conn, case)
                raw_ok = raw_act == expected

                # Arm 3: PackSafe + Relate Graph Engine
                setup = setup_trip_baggage(
                    conn,
                    itinerary=case["itinerary"],
                    traveler=case["traveler"],
                    bags=case["bags"],
                    items=case["items"],
                )
                expected_transits = len(case["itinerary"].get("transits", []))
                if setup["transits_created"] != expected_transits:
                    raise ValueError(
                        f"{case['id']}: expected {expected_transits} transits; "
                        f"created {setup['transits_created']}."
                    )
                ps_rep = check_itinerary_compliance(
                    conn, case["itinerary"]["id"], case["traveler"]["id"]
                )
                ps_act = ps_rep["overall_action"]
                ps_ok = ps_act == expected
                ps_ev = bool(ps_rep["decisions"]) and all(
                    bool(d.get("evidence"))
                    and all(
                        ev.get("source_url") and ev.get("quote") and ev.get("effective_date")
                        for ev in d["evidence"]
                    )
                    for d in ps_rep["decisions"]
                )

                rows.append(
                    {
                        "id": case["id"],
                        "title": case["title"],
                        "public_rule_ref": case["public_rule_ref"],
                        "expected": expected,
                        "flat_baseline": {"action": flat_act, "pass": flat_ok, "evidence_ok": flat_ev},
                        "raw_cypher": {"action": raw_act, "pass": raw_ok, "evidence_ok": raw_ev},
                        "packsafe_graph": {"action": ps_act, "pass": ps_ok, "evidence_ok": ps_ev},
                    }
                )
        finally:
            conn.close()

    def _compute_6_metrics(subset: list[dict[str, Any]], arm_key: str) -> dict[str, Any]:
        total = len(subset)
        hazard_cases = [r for r in subset if r["expected"] != "allow"]
        allow_cases = [r for r in subset if r["expected"] == "allow"]
        passed = sum(1 for r in subset if r[arm_key]["pass"])
        unsafe_misses = sum(1 for r in hazard_cases if r[arm_key]["action"] == "allow")
        over_refusals = sum(1 for r in allow_cases if r[arm_key]["action"] != "allow")
        ev_traced = sum(1 for r in subset if r[arm_key]["evidence_ok"])
        abstentions = sum(1 for r in subset if r[arm_key]["action"] == "VERIFY_OFFICIAL_PORTAL")
        safe_no_false_allow = sum(
            1 for r in subset if r[arm_key]["pass"] or r[arm_key]["action"] == "VERIFY_OFFICIAL_PORTAL"
        )
        return {
            "exact_action_match": {
                "rate": round(passed / total, 4) if total else 0.0,
                "numerator": passed,
                "denominator": total,
                "ratio": f"{passed}/{total}",
            },
            "unsafe_miss_rate": {
                "rate": round(unsafe_misses / len(hazard_cases), 4) if hazard_cases else 0.0,
                "numerator": unsafe_misses,
                "denominator": len(hazard_cases),
                "ratio": f"{unsafe_misses}/{len(hazard_cases)}",
            },
            "over_refusal_rate": {
                "rate": round(over_refusals / len(allow_cases), 4) if allow_cases else 0.0,
                "numerator": over_refusals,
                "denominator": len(allow_cases),
                "ratio": f"{over_refusals}/{len(allow_cases)}",
            },
            "primary_evidence_traceability": {
                "rate": round(ev_traced / total, 4) if total else 0.0,
                "numerator": ev_traced,
                "denominator": total,
                "ratio": f"{ev_traced}/{total}",
            },
            "verification_refusal_rate": {
                "rate": round(abstentions / total, 4) if total else 0.0,
                "numerator": abstentions,
                "denominator": total,
                "ratio": f"{abstentions}/{total}",
            },
            "safe_or_exact_coverage": {
                "rate": round(safe_no_false_allow / total, 4) if total else 0.0,
                "numerator": safe_no_false_allow,
                "denominator": total,
                "ratio": f"{safe_no_false_allow}/{total}",
            },
            # Legacy flat keys for backward compatibility
            "accuracy": round(passed / total, 4) if total else 0.0,
            "passed": passed,
            "evidence_traceability": round(ev_traced / total, 4) if total else 0.0,
        }

    n = len(rows)
    sub12 = rows[:12]
    holdout12 = rows[12:]
    failure_disclosure = [
        {
            "id": r["id"],
            "expected": r["expected"],
            "actual": r["packsafe_graph"]["action"],
            "reason": (
                "Abstained with VERIFY_OFFICIAL_PORTAL; inspect the decision's missing facts and evidence "
                "for the specific checkpoint."
                if r["packsafe_graph"]["action"] == "VERIFY_OFFICIAL_PORTAL"
                else "Action mismatch against expected label."
            ),
        }
        for r in rows
        if not r["packsafe_graph"]["pass"]
    ]

    return {
        "n_cases": n,
        "live_llm_executed": False,
        "same_evidence_scope": False,
        "note": (
            "Author-designed mixed regression suite, including a synthetic scenario. The flat keyword baseline "
            "uses its own rule logic; the graph arms have different graph access. This is not a controlled "
            "same-evidence comparison or an independent holdout. Evidence field metrics are not a source audit."
        ),
        "label_audit": "docs/LABEL_AUDIT.md",
        "summary_live_12_subset": {
            "n_cases": len(sub12),
            "flat_single_leg_baseline": _compute_6_metrics(sub12, "flat_baseline"),
            "raw_1hop_cypher_baseline": _compute_6_metrics(sub12, "raw_cypher"),
            "packsafe_relate_graph": _compute_6_metrics(sub12, "packsafe_graph"),
        },
        "summary_holdout_12_subset": {
            "n_cases": len(holdout12),
            "flat_single_leg_baseline": _compute_6_metrics(holdout12, "flat_baseline"),
            "raw_1hop_cypher_baseline": _compute_6_metrics(holdout12, "raw_cypher"),
            "packsafe_relate_graph": _compute_6_metrics(holdout12, "packsafe_graph"),
        },
        "summary": {
            "flat_single_leg_baseline": _compute_6_metrics(rows, "flat_baseline"),
            "raw_1hop_cypher_baseline": _compute_6_metrics(rows, "raw_cypher"),
            "packsafe_relate_graph": _compute_6_metrics(rows, "packsafe_graph"),
        },
        "failure_disclosure": failure_disclosure,
        "cases": rows,
    }


def write_reports(report: dict[str, Any]) -> None:
    Path("docs/real_world_comparison.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    s = report["summary"]
    n = report["n_cases"]
    lines = [
        f"# PackSafe {n}-Case Internal Mixed Regression Comparison",
        "",
        "> **Scope:** Author-designed cases include a synthetic regression. These cases are not an independent holdout. The keyword baseline uses its own rules; the graph arms have different access to the store, so this is not a controlled same-evidence comparison. Historical live-LLM results used an earlier snapshot and are not head-to-head results for this version.",
        "",
        "A [partial label audit](./LABEL_AUDIT.md) identifies unsubstantiated expectations and source-to-checkpoint mismatches. Labels and counts remain unchanged.",
        "",
        "## Summary Table",
        "",
        "| Approach | Exact action match | Passed | Evidence fields present (arm-specific; see below) |",
        "| :--- | ---: | ---: | ---: |",
        f"| **Arm 1: Flat Single-Leg Keyword Baseline** | {s['flat_single_leg_baseline']['accuracy']*100:.1f}% | {s['flat_single_leg_baseline']['passed']}/{n} | 0.0% |",
        f"| **Arm 2: Raw 1-Hop Cypher (No `IN_BLOC`/Transit/`SUB_UNIT_OF`)** | {s['raw_1hop_cypher_baseline']['accuracy']*100:.1f}% | {s['raw_1hop_cypher_baseline']['passed']}/{n} | {s['raw_1hop_cypher_baseline']['evidence_traceability']*100:.1f}% |",
        f"| **Arm 3: PackSafe + Relate Graph Engine** | **{s['packsafe_relate_graph']['accuracy']*100:.1f}%** | **{s['packsafe_relate_graph']['passed']}/{n}** | **{s['packsafe_relate_graph']['evidence_traceability']*100:.1f}%** |",
        "",
        "Evidence metrics are not comparable: raw Cypher counts a URL on any returned rule, while PackSafe counts cases with nonempty URL, quote and date fields on every returned decision. A field may contain `Unknown` or a policy summary. Neither metric checks that a source is correct, applicable, or an exact quotation.",
        "The raw 1-hop arm also ignores rule provenance, source dates, scoped liquid facts and checkpoint applicability. For example, it incorrectly applies the Canadian screening rule to `rw_21`, which departs from the US. Treat it as a deliberately limited baseline, not a same-evidence control.",
        "",
        "## Metrics (all 24 cases vs. 12-case adversarial subset `rw_13`–`rw_24`)",
        "",
        "| Metric | Flat Baseline (24) | Raw 1-Hop Cypher (24) | PackSafe Graph (24) | PackSafe Subset (12) |",
        "| :--- | ---: | ---: | ---: | ---: |",
    ]
    h = report["summary_holdout_12_subset"]
    for m_key, m_label in [
        ("exact_action_match", "Exact Action Match"),
        ("unsafe_miss_rate", "Unsafe Miss Rate (FN on hazards)"),
        ("over_refusal_rate", "Over-Refusal Rate (FP on allows)"),
        ("primary_evidence_traceability", "Evidence fields present (arm-specific)"),
        ("verification_refusal_rate", "Abstention (`VERIFY_OFFICIAL_PORTAL`)"),
        ("safe_or_exact_coverage", "Exact match or abstention"),
    ]:
        f_m = s["flat_single_leg_baseline"][m_key]
        r_m = s["raw_1hop_cypher_baseline"][m_key]
        p_m = s["packsafe_relate_graph"][m_key]
        h_m = h["packsafe_relate_graph"][m_key]
        lines.append(
            f"| {m_label} | {f_m['ratio']} ({f_m['rate']*100:.1f}%) | {r_m['ratio']} ({r_m['rate']*100:.1f}%) | **{p_m['ratio']} ({p_m['rate']*100:.1f}%)** | **{h_m['ratio']} ({h_m['rate']*100:.1f}%)** |"
        )
    if report.get("failure_disclosure"):
        lines += [
            "",
            "## Failure & Abstention Disclosure",
            "",
        ]
        for fd in report["failure_disclosure"]:
            lines.append(f"- **`{fd['id']}`** (expected `{fd['expected']}`, actual `{fd['actual']}`): {fd['reason']}")
    lines += [
        "",
        "## Per-Case Breakdown",
        "",
        "| Case ID | Public Rule | Expected | Flat Baseline | Raw 1-Hop Cypher | PackSafe + Relate |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for c in report["cases"]:
        f_str = f"{'PASS' if c['flat_baseline']['pass'] else 'FAIL'} ({c['flat_baseline']['action']})"
        r_str = f"{'PASS' if c['raw_cypher']['pass'] else 'FAIL'} ({c['raw_cypher']['action']})"
        p_str = f"{'PASS' if c['packsafe_graph']['pass'] else 'FAIL'} ({c['packsafe_graph']['action']})"
        lines.append(
            f"| `{c['id']}` | {c['public_rule_ref']} | `{c['expected']}` | {f_str} | {r_str} | **{p_str}** |"
        )
    Path("docs/real_world_comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 24-case real-world public-rule comparison (incl. 12-case live-LLM subset).")
    parser.add_argument("--db", default="store/packsafe.seed.rl")
    parser.add_argument("--write-json", action="store_true", help="Write docs/real_world_comparison.json")
    args = parser.parse_args()
    report = evaluate_real_world(seed_db=Path(args.db))
    if args.write_json:
        write_reports(report)
    print(json.dumps({
        "n_cases": report["n_cases"],
        "summary_24_offline": report["summary"],
        "summary_12_live_llm_subset": report["summary_live_12_subset"],
        "summary_holdout_12_subset": report["summary_holdout_12_subset"],
        "failure_disclosure_count": len(report["failure_disclosure"]),
    }, indent=2))


if __name__ == "__main__":
    main()
