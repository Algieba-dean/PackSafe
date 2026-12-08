"""Baseline vs. PackSafe Graph Engine comparison experiment.

Compares a naive flat single-leg keyword lookup baseline (no multi-leg transit
recheck_baggage matrix, no SUB_UNIT_OF anti-ghost component subtraction, no
(min_val, max_val] aggregation) against the PackSafe Relate graph engine on
the 20 regression cases in data/eval_cases.json.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from src.eval.metrics import compute_metrics, evaluate_case_output
from src.eval.runner import run_eval
from src.eval.schema import load_and_validate_cases


class FlatKeywordBaselineEngine:
    """Naive single-leg keyword lookup baseline without graph traversal or SUB_UNIT_OF."""

    def __init__(self, items_catalog_path: str | Path = "data/items_catalog.json") -> None:
        raw = json.loads(Path(items_catalog_path).read_text(encoding="utf-8"))
        self._items = {it["id"]: it for it in raw.get("items", [])}
        self._alias_map: dict[str, str] = {}
        for it in raw.get("items", []):
            self._alias_map[it["name"].lower()] = it["id"]
            for al in it.get("aliases", []):
                self._alias_map[str(al).lower()] = it["id"]
        self._splits: list[dict[str, Any]] = []
        self._learned_rules: list[dict[str, Any]] = []

    def reset_session(self) -> None:
        self._splits.clear()

    def _resolve_one(self, query: str) -> str | None:
        q = query.strip().lower()
        if q in self._items:
            return q
        if q in self._alias_map:
            return self._alias_map[q]
        for alias, iid in self._alias_map.items():
            if alias in q or q in alias:
                return iid
        return None

    def evaluate_case(self, case: dict[str, Any]) -> dict[str, Any]:
        self._splits.clear()
        legs = case["itinerary"]["legs"]
        first_leg = legs[0]
        origin_ap = first_leg["origin"]
        origin_al = first_leg["airline"]

        bag_types = {b["id"]: b["bag_type"] for b in case["bags"]}
        decisions: list[dict[str, Any]] = []

        # Naive baseline only checks origin security_airside on leg 1!
        # It ignores transit recheck_baggage, landside customs, destination customs,
        # EU 3-hop bloc rules, and aggregation limits.
        for item_entry in case["items"]:
            q = item_entry.get("item_query") or item_entry.get("item_id") or ""
            bag_type = bag_types[item_entry["bag_id"]]
            iid = self._resolve_one(q)
            if iid is None:
                decisions.append(
                    {
                        "item_query": q,
                        "bag_type": bag_type,
                        "action": "VERIFY_OFFICIAL_PORTAL",
                        "source": None,
                        "reason": "Unresolved item in flat keyword lookup.",
                    }
                )
                continue

            item = self._items[iid]
            val = item_entry.get("unit_value", item.get("default_unit_value"))
            reg_cat = item.get("reg_category")
            if not reg_cat and item.get("components"):
                comp = item["components"][0]
                reg_cat = comp.get("reg_category")
                if val is None:
                    val = comp.get("unit_value")

            action = "allow"
            source = "IATA"
            if reg_cat == "liquid_aerosol_gel":
                if bag_type == "carry_on" and val is not None and float(val) > 100.0:
                    action = "ban"
            elif reg_cat == "lithium_battery":
                if bag_type == "checked":
                    action = "ban"
                elif val is not None:
                    v = float(val)
                    if v > 160.0:
                        action = "ban"
                    elif v > 100.0:
                        action = "airline_approval"
            elif reg_cat == "controlled_medication":
                # Flat single-leg origin-only lookup misses destination customs!
                action = "allow"
            elif reg_cat == "e_cigarette":
                if bag_type == "checked":
                    action = "ban"

            decisions.append(
                {
                    "item_query": q,
                    "bag_type": bag_type,
                    "action": action,
                    "source": source,
                    "reason": f"Flat origin-leg lookup ({origin_ap}/{origin_al})",
                }
            )

        # Naive baseline does NOT perform SUB_UNIT_OF subtraction on split-pack actions
        # and only emits origin security_airside triggered scopes.
        triggered_scopes = [
            {
                "leg_order": 1,
                "airport": origin_ap,
                "bag_type": bt,
                "scopes": ["security_airside"],
            }
            for bt in sorted(set(bag_types.values()))
        ]
        severity = {
            "VERIFY_OFFICIAL_PORTAL": 5,
            "ban": 4,
            "pre_approval_required": 3,
            "airline_approval": 2,
            "allow": 1,
        }
        overall_action = (
            max((d["action"] for d in decisions), key=lambda a: severity.get(a, 0))
            if decisions
            else "allow"
        )
        return {
            "overall_action": overall_action,
            "decisions": decisions,
            "triggered_scopes": triggered_scopes,
        }


def run_baseline_comparison(
    cases_path: str | Path = "data/eval_cases.json",
    seed_db: str | Path = "store/packsafe.seed.rl",
) -> dict[str, Any]:
    """Run flat keyword baseline vs. PackSafe graph engine on the 20 eval cases."""
    cases = load_and_validate_cases(cases_path)
    baseline = FlatKeywordBaselineEngine()

    baseline_results = []
    for case in cases:
        out = baseline.evaluate_case(case)
        baseline_results.append(evaluate_case_output(case, out))
    baseline_metrics = compute_metrics(baseline_results, elapsed_seconds=0.0)

    with tempfile.TemporaryDirectory() as tmpdir:
        work_db = Path(tmpdir) / "packsafe.work.rl"
        shutil.copy2(seed_db, work_db)
        graph_metrics = run_eval(cases_path=cases_path, db_path=work_db)
        graph_results = graph_metrics.results

    categories = {
        "multi_leg_recheck": {"CASE-07", "CASE-08", "CASE-09", "CASE-20"},
        "anti_ghost_split_pack": {"CASE-11", "CASE-12", "CASE-13"},
        "interval_and_aggregation": {"CASE-02", "CASE-04", "CASE-05", "CASE-18", "CASE-20"},
    }
    category_breakdown: dict[str, Any] = {}
    for cat_name, cid_set in categories.items():
        b_sub = [r for r in baseline_results if r.case_id in cid_set]
        g_sub = [r for r in graph_results if r.case_id in cid_set]
        category_breakdown[cat_name] = {
            "cases": sorted(cid_set),
            "baseline_passed": sum(1 for r in b_sub if r.passed),
            "graph_passed": sum(1 for r in g_sub if r.passed),
            "total": len(cid_set),
        }

    return {
        "total_cases": len(cases),
        "baseline_flat_keyword": {
            "passed_cases": baseline_metrics.passed_cases,
            "pass_rate": round(baseline_metrics.pass_rate, 4),
            "false_negatives": baseline_metrics.false_negatives,
            "false_negative_rate": round(baseline_metrics.false_negative_rate, 4),
            "false_positives": baseline_metrics.false_positives,
            "false_positive_rate": round(baseline_metrics.false_positive_rate, 4),
            "scope_match_rate": round(baseline_metrics.scope_match_rate, 4),
        },
        "packsafe_graph_engine": {
            "passed_cases": graph_metrics.passed_cases,
            "pass_rate": round(graph_metrics.pass_rate, 4),
            "false_negatives": graph_metrics.false_negatives,
            "false_negative_rate": round(graph_metrics.false_negative_rate, 4),
            "false_positives": graph_metrics.false_positives,
            "false_positive_rate": round(graph_metrics.false_positive_rate, 4),
            "scope_match_rate": round(graph_metrics.scope_match_rate, 4),
        },
        "category_breakdown": category_breakdown,
    }


if __name__ == "__main__":
    print(json.dumps(run_baseline_comparison(), indent=2))
