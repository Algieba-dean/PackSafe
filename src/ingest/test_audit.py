"""Tests for rule audit splitting, --strict policy, historical date abstention, and DB/source/WASM-seed consistency."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import relate

from src.engine import check_itinerary_compliance, open_store, setup_trip_baggage
from src.ingest.audit import audit_rules
from src.ingest.validate_rules import load_all_rules

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_DB = REPO_ROOT / "store" / "packsafe.seed.rl"
RULES_DIR = REPO_ROOT / "data" / "rules"
SEED_CYPHER = REPO_ROOT / "web" / "seed" / "packsafe.seed.cypher"


def _copy_seed(tmp_path: Path) -> Path:
    dst = tmp_path / "test_seed.rl"
    shutil.copy2(SEED_DB, dst)
    return dst


def test_ingest_does_not_invent_source_fetch_times() -> None:
    conn = relate.connect(str(SEED_DB))
    try:
        rows = list(conn.execute(
            "MATCH (r:RuleTier)-[:BACKED_BY]->(e:Evidence) "
            "RETURN r.fetched_at AS fetched_at, e.retrieved_at AS retrieved_at"
        ))
    finally:
        conn.close()
    assert rows
    assert any(row["retrieved_at"] for row in rows)
    assert any(not row["retrieved_at"] for row in rows)
    assert all(row["fetched_at"] == row["retrieved_at"] for row in rows)


def test_audit_formal_missing_evidence_fails_strict(tmp_path: Path) -> None:
    db = _copy_seed(tmp_path)
    conn = relate.connect(str(db))
    try:
        conn.execute("MATCH (r:RuleTier {id: 'sq_spare_lithium_checked'})-[b:BACKED_BY]->(:Evidence) DELETE b")
    finally:
        conn.close()

    res = audit_rules(db, reference_date="2026-12-10")
    assert res["formal_missing_evidence_count"] == 1
    assert any(r["rule_id"] == "sq_spare_lithium_checked" for r in res["formal_missing_evidence"])

    proc = subprocess.run(
        [sys.executable, "-m", "src.cli", "audit-rules", "--db", str(db), "--ref-date", "2026-12-10", "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1


def test_audit_formal_missing_and_expired_last_checked_at(tmp_path: Path) -> None:
    db = _copy_seed(tmp_path)
    conn = relate.connect(str(db))
    try:
        conn.execute("MATCH (e:Evidence {id: 'ev_sq_spare_lithium_checked_20261210'}) SET e.last_checked_at = null")
        conn.execute("MATCH (e:Evidence {id: 'ev_uk_controlled_drugs_le_90d'}) SET e.last_checked_at = '2024-01-01'")
    finally:
        conn.close()

    res = audit_rules(db, max_age_days=365, reference_date="2026-12-10")
    assert res["formal_missing_last_checked_at_count"] >= 1
    assert res["formal_stale_checked_at_count"] >= 1
    assert any(r["evidence_id"] == "ev_sq_spare_lithium_checked_20261210" for r in res["formal_missing_last_checked_at"])
    assert any(r["evidence_id"] == "ev_uk_controlled_drugs_le_90d" for r in res["formal_stale_checked_at"])

    proc = subprocess.run(
        [sys.executable, "-m", "src.cli", "audit-rules", "--db", str(db), "--ref-date", "2026-12-10", "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1


def test_audit_candidate_pending_review_visible_and_not_strict_failure() -> None:
    res = audit_rules(SEED_DB, reference_date="2026-12-10")
    assert res["candidate_pending_review_count"] >= 61
    assert res["unverified_count"] == res["candidate_pending_review_count"]
    assert res["provenance_tier_counts"]["candidate_submission"] >= 61
    assert res["formal_missing_evidence_count"] == 0
    assert res["formal_invalid_evidence_count"] == 0
    assert res["candidate_marked_verified_count"] == 0
    assert res["formal_missing_last_checked_at_count"] == 0
    assert res["formal_stale_checked_at_count"] == 0

    proc = subprocess.run(
        [sys.executable, "-m", "src.cli", "audit-rules", "--db", str(SEED_DB), "--ref-date", "2026-12-10", "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0


def test_exact_quote_audit_reports_missing_without_claiming_source_verification(tmp_path: Path) -> None:
    db = _copy_seed(tmp_path)
    conn = relate.connect(str(db))
    try:
        conn.execute("MATCH (e:Evidence {id:'ev_iata_dgr_checked_spare'}) SET e.exact_quote = null")
    finally:
        conn.close()
    res = audit_rules(db, reference_date="2026-12-10")
    assert res["primary_without_exact_quote_count"] >= 1
    assert "no comparison with source" in res["exact_quote_audit_scope"]
    proc = subprocess.run(
        [sys.executable, "-m", "src.cli", "audit-rules", "--db", str(db),
         "--ref-date", "2026-12-10", "--require-exact-quotes"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 1


def test_seed_has_no_generated_rule_templates() -> None:
    rules = load_all_rules(RULES_DIR)
    assert not any((rule.get("evidence") or {}).get("provenance_tier") == "baseline_template" for rule in rules)
    res = audit_rules(SEED_DB, reference_date="2026-12-10")
    assert res["provenance_tier_counts"].get("baseline_template", 0) == 0
    from src.engine.engine import _is_authoritative_rule_row
    assert not _is_authoritative_rule_row({
        "verified": True, "evidence_id": "synthetic", "provenance_tier": "baseline_template",
    })


def test_snapshot_comparison_requires_a_real_quote_and_visible_text() -> None:
    from src.ingest.verify_evidence import compare_snapshot

    snapshot = b"<html><style>hidden passage</style><p>A real &amp; quoted passage.</p></html>"
    evidence = {"id": "ev", "source_url": "https://example.test", "exact_quote": "A real & quoted passage."}
    result = compare_snapshot(evidence, snapshot, html=True)
    assert result["quote_status"] == "match"
    assert len(result["snapshot_sha256"]) == 64
    assert compare_snapshot({**evidence, "exact_quote": None}, snapshot, html=True)["quote_status"] == "missing_quote"
    assert compare_snapshot({**evidence, "exact_quote": "hidden passage"}, snapshot, html=True)["quote_status"] == "mismatch"
    assert compare_snapshot(
        {**evidence, "exact_quote": "A linked phrase."},
        b"<p>A <a>linked phrase</a>.</p>", html=True,
    )["quote_status"] == "match"


def test_offline_source_cache_detects_changed_quotes_and_urls(tmp_path: Path) -> None:
    from src.ingest.verify_evidence import check_cache, make_cache_record

    evidence = {"id": "test_quote", "source_url": "https://example.test/rule",
                "exact_quote": "This is a real source quotation for testing."}
    record = make_cache_record(evidence, b"<p>This is a real source quotation for testing.</p>", html=True)
    (tmp_path / "test_quote.json").write_text(json.dumps(record), encoding="utf-8")
    assert check_cache(evidence, tmp_path)["status"] == "match"
    assert check_cache({**evidence, "exact_quote": "A different quotation."}, tmp_path)["status"] == "invalid"
    assert check_cache({**evidence, "source_url": "https://other.test"}, tmp_path)["status"] == "invalid"


def test_audit_candidate_erroneously_marked_verified_fails_strict(tmp_path: Path) -> None:
    db = _copy_seed(tmp_path)
    conn = relate.connect(str(db))
    try:
        conn.execute("MATCH (r:RuleTier {id: 'iata_lag_carry_gt_100'}) SET r.verified = true")
    finally:
        conn.close()

    res = audit_rules(db, reference_date="2026-12-10")
    assert res["candidate_marked_verified_count"] == 1
    assert res["formal_invalid_evidence_count"] >= 1
    assert any(r["rule_id"] == "iata_lag_carry_gt_100" for r in res["candidate_marked_verified"])

    proc = subprocess.run(
        [sys.executable, "-m", "src.cli", "audit-rules", "--db", str(db), "--ref-date", "2026-12-10", "--strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1


def test_audit_unknown_effective_date_with_fresh_checked_at_separated() -> None:
    res = audit_rules(SEED_DB, reference_date="2026-12-10")
    # lhr_t235_shampoo_carry_2l and sg_med_* have effective_date='Unknown' and fresh last_checked_at
    assert res["unknown_effective_date_formal_count"] >= 1
    assert res["unknown_effective_date_candidate_count"] >= 61
    # GOV.UK's undated page has a fresh snapshot date; its statutory effective
    # date cannot be inferred from the snapshot.
    conn = relate.connect(str(SEED_DB), read_only=True)
    try:
        uk_row = list(conn.execute(
            "MATCH (:RuleTier {id:'uk_med_carry_le_90d'})-[:BACKED_BY]->(e:Evidence) "
            "RETURN e.effective_date AS effective_date, e.last_checked_at AS last_checked_at"
        ))[0]
    finally:
        conn.close()
    assert uk_row["effective_date"] == "Unknown" and uk_row["last_checked_at"] == "2026-12-10"
    assert res["formal_stale_checked_at_count"] == 0


def test_unknown_effective_date_cannot_prove_historical_trip(tmp_path: Path) -> None:
    db = _copy_seed(tmp_path)
    conn = open_store(db)
    try:
        setup_trip_baggage(
            conn,
            itinerary={
                "id": "itin_hist_chk",
                "name": "LHR T3 historical shampoo check",
                "legs": [
                    {
                        "leg_order": 1,
                        "flight_no": "BA038",
                        "origin": "LHR",
                        "origin_terminal": "3",
                        "destination": "PEK",
                        "airline": "BA",
                    }
                ],
            },
            traveler={"id": "trav_hist_chk", "name": "Historical Check"},
            bags=[{"id": "bag_co_hist", "bag_type": "carry_on"}],
            items=[
                {
                    "item_id": "shampoo_120ml",
                    "bag_id": "bag_co_hist",
                    "qty": 1,
                    "unit_value": 120.0,
                    "container_capacity_ml": 120.0,
                    "liquid_profile": "ordinary_shampoo_nonhazardous",
                    "liquid_container_type": "nonmetal_noninsulated",
                }
            ],
        )
        rep = check_itinerary_compliance(conn, "itin_hist_chk", "trav_hist_chk", trip_date="2025-01-01")
        assert rep["overall_action"] == "VERIFY_OFFICIAL_PORTAL"
    finally:
        conn.close()


def test_db_source_files_and_browser_seed_consistent() -> None:
    rules = load_all_rules(RULES_DIR)
    source_verified = {r["id"]: bool(r.get("verified")) for r in rules}
    source_eff = {r["id"]: r["evidence"].get("effective_date") for r in rules}

    conn = relate.connect(str(SEED_DB), read_only=True)
    try:
        db_rows = list(
            conn.execute(
                "MATCH (r:RuleTier)-[:BACKED_BY]->(e:Evidence) "
                "RETURN r.id AS id, r.verified AS verified, e.effective_date AS effective_date"
            )
        )
    finally:
        conn.close()

    assert len(db_rows) == len(source_verified)
    for row in db_rows:
        rid = row["id"]
        assert row["verified"] is source_verified[rid], f"DB verified mismatch for {rid}"
        assert row["effective_date"] == source_eff[rid], f"DB effective_date mismatch for {rid}"

    cypher_text = SEED_CYPHER.read_text(encoding="utf-8")
    # Spot-check key verified & candidate rules in WASM seed cypher
    for rid in ("iata_li_checked_0_100", "sq_pb_carry_0_100", "uk_med_carry_le_90d", "lhr_t235_shampoo_carry_2l", "iata_lag_carry_gt_100"):
        assert re.search(rf"id:\s*['\"]{re.escape(rid)}['\"]", cypher_text), f"Missing {rid} in packsafe.seed.cypher"
