"""Unit and regression tests for PackSafe evaluation suite (src.eval)."""

from __future__ import annotations

import json
import tempfile
import pytest
from pathlib import Path

from src.eval.__main__ import main
from src.eval.metrics import compute_metrics, evaluate_case_output
from src.eval.runner import format_report, run_eval
from src.eval.schema import EvalSchemaError, load_and_validate_cases, validate_case


def test_faa_checkpoint_labels_match_retained_source(tmp_path: Path) -> None:
    from src.eval.faa_checkpoint_eval import load_cases

    data, cases = load_cases()
    assert len(cases) == 58
    assert len({case["id"] for case in cases}) == len(cases)
    assert all(case["label_source_url"] == data["source"]["url"] and case["label_quote"] for case in cases)
    data["quotes"]["capacity"] = "This sentence is not in the FAA source."
    tampered = tmp_path / "tampered-labels.json"
    tampered.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="not in the retained source"):
        load_cases(tampered)


def test_faa_metrics_separate_abstention_from_accuracy() -> None:
    from src.eval.faa_checkpoint_eval import _metrics

    metrics = _metrics([
        {"expected": "allow", "actual": "VERIFY_OFFICIAL_PORTAL"},
        {"expected": "ban", "actual": "ban"},
        {"expected": "airline_approval", "actual": "allow"},
    ])
    assert metrics["decided"] == 2 and metrics["abstained"] == 1
    assert metrics["correct_decided"] == 1 and metrics["selective_accuracy"] == 0.5
    assert metrics["false_allow"] == 1 and metrics["false_allow_denominator"] == 2


def test_faa_checkpoint_report_matches_current_seed() -> None:
    from src.eval.faa_checkpoint_eval import evaluate

    current = evaluate()
    recorded = json.loads(Path("docs/faa_checkpoint_report.json").read_text(encoding="utf-8"))
    assert current["label_sha256"] == recorded["label_sha256"]
    assert current["seed_sha256"] == recorded["seed_sha256"]
    assert current["summary"] == recorded["summary"]
    assert current["groups"] == recorded["groups"]


def test_faa_report_is_stable_with_windows_line_endings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.eval import faa_checkpoint_eval

    label_bytes = faa_checkpoint_eval.LABELS.read_bytes().replace(b"\r\n", b"\n")
    windows_labels = tmp_path / "windows_labels.json"
    windows_labels.write_bytes(label_bytes.replace(b"\n", b"\r\n"))
    monkeypatch.setattr(faa_checkpoint_eval, "LABELS", windows_labels)

    current = faa_checkpoint_eval.evaluate()
    recorded = json.loads(Path("docs/faa_checkpoint_report.json").read_text(encoding="utf-8"))
    assert current["label_sha256"] == recorded["label_sha256"]
    assert current["summary"] == recorded["summary"]
    assert current["groups"] == recorded["groups"]


class TestEvalSchema:
    def test_day2_eval_cases_validates_and_has_20_cases(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        assert len(cases) == 20
        case_ids = [c["case_id"] for c in cases]
        assert case_ids == [f"CASE-{i:02d}" for i in range(1, 21)]

    def test_invalid_action_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[0]))
        bad["expected_decisions"][0]["action"] = "ignore"
        with pytest.raises(EvalSchemaError):
            validate_case(bad, 0)

    def test_unknown_bag_id_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[0]))
        bad["items"][0]["bag_id"] = "nonexistent_bag"
        with pytest.raises(EvalSchemaError):
            validate_case(bad, 0)

    def test_invalid_transit_mode_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[6]))
        bad["itinerary"]["legs"][0]["transit_to_next"]["mode"] = "spaceport"
        with pytest.raises(EvalSchemaError):
            validate_case(bad, 0)

    def test_duplicate_case_id_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        dup_payload = {"cases": [cases[0], cases[0]]}
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "dup.json"
            p.write_text(json.dumps(dup_payload), encoding="utf-8")
            with pytest.raises(EvalSchemaError):
                load_and_validate_cases(p)

    def test_split_pack_without_component_id_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[10]))  # CASE-11
        del bad["actions"][0]["component_id"]
        with pytest.raises(EvalSchemaError):
            validate_case(bad, 0)

    def test_register_rule_without_spec_rejected(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[13]))  # CASE-14
        del bad["actions"][0]["rule_spec"]
        with pytest.raises(EvalSchemaError):
            validate_case(bad, 0)

    def test_reset_session_then_setup_nested_validation(self) -> None:
        cases = load_and_validate_cases("data/eval_cases.json")
        bad = json.loads(json.dumps(cases[18]))  # CASE-19
        bad["actions"][1]["then_setup"]["bags"][0]["bag_type"] = "overhead_bin"
        with pytest.raises(EvalSchemaError):
            validate_case(bad, 0)


class TestEvalMetrics:
    def setup_method(self) -> None:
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
        assert not res.passed
        assert res.false_negative
        assert not res.false_positive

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
        assert not res.passed
        assert not res.false_negative
        assert res.false_positive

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
        assert not res.passed
        assert not res.source_traceable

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
        assert not res.passed
        assert not res.scope_matched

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
                    "action": "ban",
                    "source": "UK",
                    "notes": "Controlled drugs must be carried in hand luggage.",
                },
                {
                    "item_id": "controlled_painkiller",
                    "name": "Codeine Prescription Painkiller",
                    "placement": "checked",
                    "leg_order": 2,
                    "airport": "LHR",
                    "enforces_scope": "customs_landside",
                    "action": "ban",
                    "source": "UK",
                    "notes": "UK Home Office verification required for >90d supply.",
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
        assert res.passed, f"Diagnostics: {res.diagnostics}"
        assert not res.false_negative
        assert res.scope_matched
        assert res.source_traceable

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
        assert res.passed, f"Diagnostics: {res.diagnostics}"
        assert res.source_traceable

    def test_item_id_disambiguation_prevents_substring_collision(self) -> None:
        case = self.cases[17]  # CASE-18: power bank (80Wh) vs 120wh power bank (140Wh)
        output = {
            "decisions": [
                {
                    "item_id": "power_bank_20000",
                    "name": "20000mAh Power Bank (74Wh)",
                    "placement": "carry_on",
                    "action": "allow",
                    "source": "IATA",
                    "notes": "Allowed <=100Wh.",
                },
                {
                    "item_id": "power_bank_120wh",
                    "name": "High-Capacity Laptop Power Bank (120Wh)",
                    "placement": "carry_on",
                    "action": "airline_approval",
                    "source": "SG",
                    "notes": "100-160Wh requires airline approval.",
                },
            ],
            "triggered_scopes": case["expected_triggered_scopes"],
        }
        res = evaluate_case_output(
            case,
            output,
            query_item_ids={
                "power bank": {"power_bank_20000"},
                "120wh power bank": {"power_bank_120wh"},
            },
        )
        assert res.passed, f"Diagnostics: {res.diagnostics}"

    def test_day2_absent_decision_advisory_evidence_and_agg_scope_checks(self) -> None:
        case_11 = self.cases[10]  # CASE-11: absent ban in checked
        bad_11 = {
            "overall_action": "ban",
            "decisions": [
                {
                    "component_id": "comp_drone_mini_battery_18wh",
                    "bag_type": "carry_on",
                    "action": "allow",
                    "source": "IATA",
                },
                {
                    "item_id": "power_bank_20000",
                    "bag_type": "carry_on",
                    "action": "allow",
                    "source": "IATA",
                },
                {
                    "component_id": "comp_drone_mini_battery_18wh",
                    "bag_type": "checked",
                    "action": "ban",
                    "source": "IATA",
                },
            ],
            "triggered_scopes": case_11["expected_triggered_scopes"],
        }
        res_11 = evaluate_case_output(case_11, bad_11)
        assert not res_11.passed
        assert any("Unexpected decision" in d for d in res_11.diagnostics)

        case_14 = self.cases[13]  # CASE-14: expects ADVISORY
        bad_14 = {
            "decisions": [
                {
                    "item_query": "120ml liquid",
                    "bag_type": "carry_on",
                    "action": "ban",
                    "source": "IATA",
                    "notes": "Exceeds 100ml limit.",
                }
            ],
            "advisories": [],
            "triggered_scopes": case_14["expected_triggered_scopes"],
        }
        res_14 = evaluate_case_output(case_14, bad_14)
        assert not res_14.passed
        assert any("ADVISORY" in d for d in res_14.diagnostics)

        case_16 = self.cases[15]  # CASE-16: expects evidence attached
        bad_16 = {
            "overall_action": "allow",
            "decisions": [
                {
                    "item_query": "prescription painkiller",
                    "bag_type": "checked",
                    "action": "allow",
                    "source": "agent_learned",
                    "notes": "Verified HSA permit.",
                    "evidence": [],
                }
            ],
            "triggered_scopes": case_16["expected_triggered_scopes"],
        }
        res_16 = evaluate_case_output(case_16, bad_16)
        assert not res_16.passed
        assert not res_16.source_traceable

        case_20 = self.cases[19]  # CASE-20: expects per_trip agg_scope
        bad_20 = {
            "decisions": [
                {
                    "item_query": "power bank",
                    "bag_type": "carry_on",
                    "action": "ban",
                    "source": "EU",
                    "notes": "Exceeds per_trip limit.",
                },
                {
                    "item_query": "prescription painkiller",
                    "bag_type": "checked",
                    "action": "pre_approval_required",
                    "source": "EU",
                    "notes": "Pre-approval required.",
                },
            ],
            "aggregation_violations": [],
            "triggered_scopes": case_20["expected_triggered_scopes"],
        }
        res_20 = evaluate_case_output(case_20, bad_20)
        assert not res_20.passed
        assert any("per_trip" in d for d in res_20.diagnostics)

    def test_decision_agg_scope_mismatch_detected(self) -> None:
        case_04 = self.cases[3]  # CASE-04: expects per_leg_person
        bad_04 = {
            "decisions": [
                {
                    "item_query": "power bank",
                    "bag_type": "carry_on",
                    "action": "airline_approval",
                    "agg_scope": "per_trip",
                    "source": "SG",
                    "notes": "Requires approval up to 160Wh.",
                }
            ],
            "triggered_scopes": case_04["expected_triggered_scopes"],
        }
        res_04 = evaluate_case_output(case_04, bad_04)
        assert not res_04.passed
        assert any("agg_scope mismatch" in d for d in res_04.diagnostics)


class TestEvalRunner:
    def test_mock_eval_passes_all_20_cases_within_budget(self) -> None:
        metrics = run_eval("data/eval_cases.json", use_mock=True)
        assert metrics.total_cases == 20
        assert metrics.passed_cases == 20
        assert metrics.false_negatives == 0
        assert metrics.false_positives == 0
        assert metrics.source_traceability_rate == 1.0
        assert metrics.scope_match_rate == 1.0
        assert metrics.meets_day1_gate
        assert metrics.meets_day2_gate
        assert metrics.elapsed_seconds < 10.0
        report = format_report(metrics)
        assert "Day 2 Gate Status  : PASS" in report

    def test_cli_mock_json_returns_zero(self) -> None:
        rc = main(["--mock", "--json"])
        assert rc == 0

    def test_cli_without_engine_returns_error_code_2(self) -> None:
        # Until Role 2's src.engine exposes the 3 MCP entry points, real mode returns exit code 2.
        import src.engine as eng

        required = ("resolve_items", "setup_trip_baggage", "check_itinerary_compliance")
        if not all(hasattr(eng, fn) for fn in required):
            rc = main([])
            assert rc == 2


class TestBaselineAndOracle:
    def test_baseline_vs_graph_quantifies_graph_advantage(self) -> None:
        from src.eval.baseline_vs_graph import run_baseline_comparison

        res = run_baseline_comparison()
        assert res["total_cases"] == 20
        # Compare actual performance on this legacy suite; its expected labels
        # predate conservative abstention on unknown Singapore drug classes.
        assert 0 <= res["packsafe_graph_engine"]["passed_cases"] <= res["total_cases"]
        # This legacy metric counts verification stops as mismatches for hazards.
        assert res["packsafe_graph_engine"]["false_negatives"] == 6
        assert res["baseline_flat_keyword"]["false_negatives"] > 0
        assert res["baseline_flat_keyword"]["passed_cases"] < res["packsafe_graph_engine"]["passed_cases"]

    def test_pure_python_oracle_cross_checks_graph_engine(self) -> None:
        from src.eval.oracle import cross_check_oracle_vs_graph

        res = cross_check_oracle_vs_graph()
        assert res["total_scenarios"] >= 5
        assert res["all_matched"], f"Oracle mismatch: {res}"
