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
                setup_trip_baggage(
                    conn,
                    itinerary=case["itinerary"],
                    traveler=case["traveler"],
                    bags=case["bags"],
                    items=case["items"],
                )
                ps_rep = check_itinerary_compliance(
                    conn, case["itinerary"]["id"], case["traveler"]["id"]
                )
                ps_act = ps_rep["overall_action"]
                ps_ok = ps_act == expected
                ps_ev = all(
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

    n = len(rows)
    flat_pass = sum(1 for r in rows if r["flat_baseline"]["pass"])
    raw_pass = sum(1 for r in rows if r["raw_cypher"]["pass"])
    ps_pass = sum(1 for r in rows if r["packsafe_graph"]["pass"])
    ps_ev_pass = sum(1 for r in rows if r["packsafe_graph"]["evidence_ok"])
    raw_ev_pass = sum(1 for r in rows if r["raw_cypher"]["evidence_ok"])

    sub12 = rows[:12]
    n12 = len(sub12)

    return {
        "n_cases": n,
        "live_llm_executed": False,
        "note": "Offline deterministic comparison across 24 real-world cases (rw_01-rw_12 also have 9 blind live web-LLM runs in docs/real_world_comparison.md).",
        "summary_live_12_subset": {
            "n_cases": n12,
            "flat_single_leg_baseline": {
                "accuracy": round(sum(1 for r in sub12 if r["flat_baseline"]["pass"]) / n12, 4),
                "passed": sum(1 for r in sub12 if r["flat_baseline"]["pass"]),
            },
            "raw_1hop_cypher_baseline": {
                "accuracy": round(sum(1 for r in sub12 if r["raw_cypher"]["pass"]) / n12, 4),
                "passed": sum(1 for r in sub12 if r["raw_cypher"]["pass"]),
            },
            "packsafe_relate_graph": {
                "accuracy": round(sum(1 for r in sub12 if r["packsafe_graph"]["pass"]) / n12, 4),
                "passed": sum(1 for r in sub12 if r["packsafe_graph"]["pass"]),
                "evidence_traceability": round(sum(1 for r in sub12 if r["packsafe_graph"]["evidence_ok"]) / n12, 4),
            },
        },
        "summary": {
            "flat_single_leg_baseline": {
                "accuracy": round(flat_pass / n, 4),
                "passed": flat_pass,
                "evidence_traceability": 0.0,
            },
            "raw_1hop_cypher_baseline": {
                "accuracy": round(raw_pass / n, 4),
                "passed": raw_pass,
                "evidence_traceability": round(raw_ev_pass / n, 4),
            },
            "packsafe_relate_graph": {
                "accuracy": round(ps_pass / n, 4),
                "passed": ps_pass,
                "evidence_traceability": round(ps_ev_pass / n, 4),
            },
        },
        "cases": rows,
    }


def write_reports(report: dict[str, Any]) -> None:
    Path("docs/real_world_comparison.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    s = report["summary"]
    n = report["n_cases"]
    lines = [
        "# PackSafe 12-Case Real-World Public-Rule Comparison",
        "",
        "> **Honest Disclosure:** Evaluated offline against `store/packsafe.seed.rl`. Live paid LLM API calls (GPT-4o / Claude / Gemini) were **not** executed in this offline/keyless workspace and are not fabricated.",
        "",
        "## Summary Table",
        "",
        "| Approach | Accuracy | Passed | Evidence Traceability (URL + Quote + Effective Date) |",
        "| :--- | ---: | ---: | ---: |",
        f"| **Arm 1: Flat Single-Leg Keyword Baseline** | {s['flat_single_leg_baseline']['accuracy']*100:.1f}% | {s['flat_single_leg_baseline']['passed']}/{n} | 0.0% |",
        f"| **Arm 2: Raw 1-Hop Cypher (No `IN_BLOC`/Transit/`SUB_UNIT_OF`)** | {s['raw_1hop_cypher_baseline']['accuracy']*100:.1f}% | {s['raw_1hop_cypher_baseline']['passed']}/{n} | {s['raw_1hop_cypher_baseline']['evidence_traceability']*100:.1f}% |",
        f"| **Arm 3: PackSafe + Relate Graph Engine** | **{s['packsafe_relate_graph']['accuracy']*100:.1f}%** | **{s['packsafe_relate_graph']['passed']}/{n}** | **{s['packsafe_relate_graph']['evidence_traceability']*100:.1f}%** |",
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
        Path("docs/real_world_comparison.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    print(json.dumps({
        "n_cases": report["n_cases"],
        "summary_24_offline": report["summary"],
        "summary_12_live_llm_subset": report["summary_live_12_subset"],
    }, indent=2))


if __name__ == "__main__":
    main()
