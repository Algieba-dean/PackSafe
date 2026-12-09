"""Tests for the 36-case internal benchmark and CLI replay bundle fact preservation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from src.eval.internal_36 import run_internal_36

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_DB = REPO_ROOT / "store" / "packsafe.seed.rl"


def test_internal_36_reports_failures_and_unsafe_misses() -> None:
    rep = run_internal_36(SEED_DB)
    assert rep["sha256_verified"] is True
    assert rep["dataset_provenance"] == "internal_human_annotated"
    ps = rep["packsafe_graph_engine"]
    assert ps["false_allow"] == "0/36"
    assert ps["false_ban"] == "0/36"
    assert ps["proper_abstain"] == "15/15"
    assert {case["case_id"] for case in rep["failed_cases"]} == {
        case["case_id"] for case in rep["case_results"] if not case["passed"]
    }
    assert any(case["expected_overall_action"] != case["observed_overall_action"]
               for case in rep["failed_cases"])
    assert any(not case["evidence_match"] for case in rep["failed_cases"])


def test_cli_replay_preserves_terminal_container_and_med_facts(tmp_path: Path) -> None:
    bundle_t3 = {
        "itinerary": {
            "id": "itin_rep_lhr_t3",
            "legs": [
                {
                    "leg_order": 1,
                    "flight_no": "BA117",
                    "origin": "LHR",
                    "origin_terminal": "3",
                    "destination": "JFK",
                    "airline": "BA",
                }
            ],
        },
        "bags": [{"id": "b_co", "bag_type": "carry_on"}],
        "items": [
            {
                "packed_unit_id": "pu_1",
                "bag_id": "b_co",
                "item_id": "shampoo_120ml",
                "qty": 1,
                "unit_value": 120.0,
                "container_capacity_ml": 2000.0,
                "liquid_profile": "ordinary_shampoo_nonhazardous",
                "liquid_container_type": "nonmetal_noninsulated",
            }
        ],
        "trip_date": "2026-12-10",
    }
    p_t3 = tmp_path / "bundle_t3.json"
    p_t3.write_text(json.dumps(bundle_t3), encoding="utf-8")
    proc_t3 = subprocess.run(
        [sys.executable, "-m", "src.cli", "replay", "--db", str(SEED_DB), "--input", str(p_t3)],
        capture_output=True,
        text=True,
        check=True,
    )
    rep_t3 = json.loads(proc_t3.stdout)
    assert rep_t3["overall_action"] == "allow"

    # Counterfactual: switch only terminal to T4 -> must abstain
    bundle_t4 = json.loads(json.dumps(bundle_t3))
    bundle_t4["itinerary"]["legs"][0]["origin_terminal"] = "4"
    p_t4 = tmp_path / "bundle_t4.json"
    p_t4.write_text(json.dumps(bundle_t4), encoding="utf-8")
    proc_t4 = subprocess.run(
        [sys.executable, "-m", "src.cli", "replay", "--db", str(SEED_DB), "--input", str(p_t4)],
        capture_output=True,
        text=True,
        check=True,
    )
    rep_t4 = json.loads(proc_t4.stdout)
    assert rep_t4["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
