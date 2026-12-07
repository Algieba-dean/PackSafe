"""Unit and regression tests for PackSafe evaluation suite (src.eval)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.eval.__main__ import main
from src.eval.metrics import compute_metrics, evaluate_case_output
from src.eval.runner import format_report, run_eval
from src.eval.schema import EvalSchemaError, load_and_validate_cases, validate_case


class EvalSchemaTests(unittest.TestCase):
    def test_day1_eval_cases_validates_and_has_10_cases(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        self.assertEqual(len(cases), 10)
        case_ids = [c["case_id"] for c in cases]
        self.assertEqual(
            case_ids,
            [f"CASE-{i:02d}" for i in range(1, 11)],
        )

    def test_invalid_action_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[0]))
        bad["expected_decisions"][0]["action"] = "ignore"
        with self.assertRaises(EvalSchemaError):
            validate_case(bad, 0)

    def test_unknown_bag_id_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[0]))
        bad["items"][0]["bag_id"] = "nonexistent_bag"
        with self.assertRaises(EvalSchemaError):
            validate_case(bad, 0)

    def test_invalid_transit_mode_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[6]))
        bad["itinerary"]["legs"][0]["transit_to_next"]["mode"] = "spaceport"
        with self.assertRaises(EvalSchemaError):
            validate_case(bad, 0)

    def test_duplicate_case_id_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        dup_payload = {"cases": [cases[0], cases[0]]}
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "dup.json"
            p.write_text(json.dumps(dup_payload), encoding="utf-8")
            with self.assertRaises(EvalSchemaError):
                load_and_validate_cases(p)


class EvalMetricsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cases = load_and_validate_cases("data/eval_cases.json")

    def test_false_negative_detected_when_hazard_allowed(self) -> None:
        case = self.cases[0]  # CASE-01: 120ml carry-on liquid -> ban
        bad_output = {
            "decisions": [
                {
                    "item_query": "120ml liquid",
                    "bag_type": "carry_on",
                    "action": "allow",
                    "source": "IATA",
                    "reason": "Allowed",
                }
            ],
            "triggered_scopes": case["expected_triggered_scopes"],
        }
        res = evaluate_case_output(case, bad_output)
        self.assertFalse(res.passed)
        self.assertTrue(res.false_negative)
        self.assertFalse(res.false_positive)

    def test_false_positive_detected_when_safe_item_banned(self) -> None:
        case = self.cases[2]  # CASE-03: 80Wh power bank -> allow
        bad_output = {
            "decisions": [
                {
                    "item_query": "power bank",
                    "bag_type": "carry_on",
                    "action": "ban",
                    "source": "IATA",
                    "reason": "Banned",
                }
            ],
            "triggered_scopes": case["expected_triggered_scopes"],
        }
        res = evaluate_case_output(case, bad_output)
        self.assertFalse(res.passed)
        self.assertFalse(res.false_negative)
        self.assertTrue(res.false_positive)

    def test_missing_source_breaks_traceability(self) -> None:
        case = self.cases[2]
        bad_output = {
            "decisions": [
                {
                    "item_query": "power bank",
                    "bag_type": "carry_on",
                    "action": "allow",
                    "source": "",
                    "reason": "Allowed",
                }
            ],
            "triggered_scopes": case["expected_triggered_scopes"],
        }
        res = evaluate_case_output(case, bad_output)
        self.assertFalse(res.passed)
        self.assertFalse(res.source_traceable)

    def test_scope_mismatch_detected(self) -> None:
        case = self.cases[6]  # CASE-07: airside + recheck=false
        bad_scopes = json.loads(json.dumps(case["expected_triggered_scopes"]))
        for entry in bad_scopes:
            if entry["airport"] == "SIN" and entry["bag_type"] == "checked":
                entry["scopes"] = ["security_airside"]
        bad_output = {
            "decisions": [
                {
                    "item_query": "power bank",
                    "bag_type": "carry_on",
                    "action": "allow",
                    "source": "IATA",
                    "reason": "ok",
                },
                {
                    "item_query": "prescription painkiller",
                    "bag_type": "checked",
                    "action": "pre_approval_required",
                    "source": "UK",
                    "reason": "pre-approval",
                },
            ],
            "triggered_scopes": bad_scopes,
        }
        res = evaluate_case_output(case, bad_output)
        self.assertFalse(res.passed)
        self.assertFalse(res.scope_matched)

    def test_t02_contract_fields_and_strictest_decision_selection(self) -> None:
        case = self.cases[6]  # CASE-07: PEK -> SIN (airside, no recheck) -> LHR
        t02_output = {
            "decisions": [
                {
                    "item_id": "power_bank_20000",
                    "name": "20000mAh Power Bank (74Wh)",
                    "placement": "carry_on",
                    "leg_order": 1,
                    "airport": "PEK",
                    "enforces_scope": "security_airside",
                    "action": "allow",
                    "source": "IATA",
                    "notes": "Allowed in carry-on.",
                },
                {
                    "item_id": "power_bank_20000",
                    "name": "20000mAh Power Bank (74Wh)",
                    "placement": "carry_on",
                    "leg_order": 1,
                    "airport": "SIN",
                    "enforces_scope": "security_airside",
                    "action": "allow",
                    "source": "IATA",
                    "notes": "Allowed in transit security.",
                },
                {
                    "item_id": "power_bank_20000",
                    "name": "20000mAh Power Bank (74Wh)",
                    "placement": "carry_on",
                    "leg_order": 2,
                    "airport": "LHR",
                    "enforces_scope": "customs_landside",
                    "action": "allow",
                    "source": "IATA",
                    "notes": "Allowed at destination customs.",
                },
                {
                    "item_id": "controlled_painkiller",
                    "name": "Codeine Prescription Painkiller",
                    "placement": "checked",
                    "leg_order": 1,
                    "airport": "PEK",
                    "enforces_scope": "security_airside",
                    "action": "allow",
                    "source": "IATA",
                    "notes": "No airside restriction.",
                },
                {
                    "item_id": "controlled_painkiller",
                    "name": "Codeine Prescription Painkiller",
                    "placement": "checked",
                    "leg_order": 2,
                    "airport": "LHR",
                    "enforces_scope": "customs_landside",
                    "action": "pre_approval_required",
                    "source": "UK",
                    "notes": "UK Home Office requires pre-approval.",
                },
            ],
        }
        res = evaluate_case_output(
            case,
            t02_output,
            query_item_ids={
                "power bank": {"power_bank_20000"},
                "prescription painkiller": {"controlled_painkiller"},
            },
        )
        self.assertTrue(res.passed, msg=f"Diagnostics: {res.diagnostics}")
        self.assertFalse(res.false_negative)
        self.assertTrue(res.scope_matched)
        self.assertTrue(res.source_traceable)

    def test_t02_unresolved_items_and_agg_violations_supported(self) -> None:
        case = self.cases[9]  # CASE-10: unresolved item
        t02_output = {
            "decisions": [
                {
                    "item_id": None,
                    "unresolved_query": "unlabeled custom chemical sample",
                    "placement": "carry_on",
                    "leg_order": 1,
                    "airport": "PEK",
                    "enforces_scope": "security_airside",
                    "action": "VERIFY_OFFICIAL_PORTAL",
                    "source": None,
                    "notes": "Unresolved item.",
                },
                {
                    "item_id": None,
                    "unresolved_query": "unlabeled custom chemical sample",
                    "placement": "carry_on",
                    "leg_order": 1,
                    "airport": "SIN",
                    "enforces_scope": "customs_landside",
                    "action": "VERIFY_OFFICIAL_PORTAL",
                    "source": None,
                    "notes": "Unresolved item.",
                },
            ],
            "unresolved_items": [
                {
                    "unresolved_query": "unlabeled custom chemical sample",
                    "placement": "carry_on",
                    "action": "VERIFY_OFFICIAL_PORTAL",
                }
            ],
        }
        res = evaluate_case_output(case, t02_output)
        self.assertTrue(res.passed, msg=f"Diagnostics: {res.diagnostics}")
        self.assertTrue(res.source_traceable)


class EvalRunnerTests(unittest.TestCase):
    def test_mock_eval_passes_all_10_cases_within_budget(self) -> None:
        metrics = run_eval("data/eval_cases.json", use_mock=True)
        self.assertEqual(metrics.total_cases, 10)
        self.assertEqual(metrics.passed_cases, 10)
        self.assertEqual(metrics.false_negatives, 0)
        self.assertEqual(metrics.false_positives, 0)
        self.assertEqual(metrics.source_traceability_rate, 1.0)
        self.assertEqual(metrics.scope_match_rate, 1.0)
        self.assertTrue(metrics.meets_day1_gate)
        self.assertLess(metrics.elapsed_seconds, 10.0)
        report = format_report(metrics)
        self.assertIn("Day 1 Gate Status  : PASS", report)

    def test_cli_mock_json_returns_zero(self) -> None:
        rc = main(["--mock", "--json"])
        self.assertEqual(rc, 0)

    def test_cli_without_engine_returns_error_code_2(self) -> None:
        # Until Role 2's src.engine exposes the 3 MCP entry points, real mode returns exit code 2.
        import src.engine as eng

        required = ("resolve_items", "setup_trip_baggage", "check_itinerary_compliance")
        if not all(hasattr(eng, fn) for fn in required):
            rc = main([])
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
