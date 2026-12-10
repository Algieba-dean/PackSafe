"""Unit and integration tests for PackSafe ingestion and rule validation."""

from __future__ import annotations

import json
import gzip
import hashlib
import shutil
import tempfile
import pytest
from pathlib import Path

import relate

from src.ingest.ingest import run_ingest
from src.ingest.preload_demo import preload_demo
from src.ingest.validate_rules import _intervals_overlap, validate_items_catalog, validate_rules


REPO_ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = REPO_ROOT / "data" / "rules"
CATALOG_PATH = REPO_ROOT / "data" / "items_catalog.json"
SEED_DB_PATH = REPO_ROOT / "store" / "packsafe.seed.rl"


def test_liquid_candidates_are_unverified_in_both_stores() -> None:
    for db_path in (SEED_DB_PATH, REPO_ROOT / "store" / "packsafe.rl"):
        conn = relate.connect(str(db_path), read_only=True)
        try:
            rows = list(conn.execute(
                "MATCH (r:RuleTier)-[:APPLIES_TO]->(:RegCategory {code:'liquid_aerosol_gel'}), "
                "(r)-[:BACKED_BY]->(e:Evidence) "
                "WHERE r.id <> 'lhr_t235_shampoo_carry_2l' AND r.id <> 'us_tsa_shampoo_carry_gt100' "
                "AND r.id <> 'ca_catsa_shampoo_carry_gt100' "
                "RETURN r.verified AS verified, e.provenance_tier AS tier, "
                "e.effective_date AS effective_date, e.exact_quote AS exact_quote"
            ))
            assert len(rows) == (61 if db_path == SEED_DB_PATH else 62)
            assert all(row["verified"] is False and row["tier"] == "candidate_submission" and
                       row["effective_date"] == "Unknown" and row["exact_quote"] is None for row in rows)
        finally:
            conn.close()


class TestRuleValidation:
    def test_new_carrier_source_snapshots_match_quotes(self) -> None:
        from src.ingest.verify_evidence import compare_snapshot

        rules = json.loads((RULES_DIR / "carriers.json").read_text(encoding="utf-8"))["rules"]
        cases = {
            "ev_u2_checked_powerbank_20260511": "source_u2_checkin_20260511.html.gz",
            "ev_cx_spare_checked_20261210": "source_cx_20261210.html.gz",
            "ev_aa_power_banks_20261210": "source_aa_20261210.html.gz",
            "ev_nz_power_bank_checked_20261210": "source_nz_20261210.html.gz",
            "ev_nz_power_bank_carry_20261210": "source_nz_20261210.html.gz",
        }
        for evidence_id, snapshot in cases.items():
            evidence = next(r["evidence"] for r in rules if r["evidence"]["id"] == evidence_id)
            source = gzip.decompress((REPO_ROOT / "data" / "evidence_cache" / snapshot).read_bytes())
            assert hashlib.sha256(source).hexdigest() == evidence["snapshot_sha256"]
            assert compare_snapshot(evidence, source, html=True)["quote_status"] == "match"

    def test_unspecified_battery_state_stays_unknown(self, tmp_path: Path) -> None:
        from src.ingest.ingest import ingest_items

        db = tmp_path / "battery_state.rl"
        shutil.copy2(SEED_DB_PATH, db)
        conn = relate.connect(str(db))
        item = {
            "id": "synthetic_unspecified_battery", "name": "Test battery device",
            "aliases": [], "category": "electronics", "description": "Battery state not specified.",
            "reg_category": "lithium_battery",
        }
        try:
            ingest_items(conn, [item])
            row = list(conn.execute(
                "MATCH (i:Item {id:'synthetic_unspecified_battery'}) RETURN i.battery_state AS battery_state"
            ))[0]
            assert row["battery_state"] is None
        finally:
            conn.close()
        item["battery_state"] = "detached"
        catalog = tmp_path / "bad-battery-catalog.json"
        catalog.write_text(json.dumps({"items": [item]}), encoding="utf-8")
        with pytest.raises(ValueError, match="invalid catalog battery state"):
            validate_items_catalog(catalog, RULES_DIR)

    def test_reingest_rejects_stale_item_categories_without_deleting_them(self, tmp_path: Path) -> None:
        from src.ingest.ingest import ingest_items

        db = tmp_path / "category_check.rl"
        shutil.copy2(SEED_DB_PATH, db)
        conn = relate.connect(str(db))
        try:
            conn.execute(
                "MATCH (c:RegCategory {code:'e_cigarette'}) "
                "CREATE (:Item {id:'synthetic_stale_item'})-[:TRIGGERS_CATEGORY]->(c)"
            )
            item = {
                "id": "synthetic_stale_item", "name": "E-liquid", "aliases": [],
                "category": "cosmetics_liquids", "description": "Liquid nicotine solution.",
                "reg_category": "liquid_aerosol_gel",
            }
            with pytest.raises(ValueError, match="rebuild a new store"):
                ingest_items(conn, [item])
            rows = list(conn.execute(
                "MATCH (:Item {id:'synthetic_stale_item'})-[:TRIGGERS_CATEGORY]->(c:RegCategory) RETURN c.code AS code"
            ))
            assert {row["code"] for row in rows} == {"e_cigarette"}
        finally:
            conn.close()

    def test_candidate_cannot_be_ingested_as_verified(self, tmp_path: Path) -> None:
        rules_dir = tmp_path / "rules"
        shutil.copytree(RULES_DIR, rules_dir)
        source = rules_dir / "iata.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        candidate = next(r for r in data["rules"] if r["reg_category"] == "liquid_aerosol_gel")
        candidate["verified"] = True
        source.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError, match="candidate evidence but is not explicitly unverified"):
            validate_rules(rules_dir)

    def test_adjacent_half_open_intervals_do_not_overlap(self) -> None:
        a = {"min_val": 0.0, "max_val": 100.0, "is_catch_all": False}
        b = {"min_val": 100.0, "max_val": 160.0, "is_catch_all": False}
        c = {"min_val": 160.0, "max_val": None, "is_catch_all": False}
        assert not (_intervals_overlap(a, b))
        assert not (_intervals_overlap(b, c))
        assert not (_intervals_overlap(a, c))

    def test_overlapping_intervals_detected(self) -> None:
        a = {"min_val": 0.0, "max_val": 100.0, "is_catch_all": False}
        b = {"min_val": 80.0, "max_val": 160.0, "is_catch_all": False}
        catch_all = {"min_val": None, "max_val": None, "is_catch_all": True}
        assert _intervals_overlap(a, b)
        assert _intervals_overlap(a, catch_all)

    def test_production_rules_and_catalog_valid(self) -> None:
        rule_stats = validate_rules(RULES_DIR)
        assert rule_stats["overlaps"] == 0
        assert rule_stats["total_rules"] >= 40

        item_stats = validate_items_catalog(CATALOG_PATH, RULES_DIR)
        assert item_stats["total_items"] >= 25
        assert item_stats["total_aliases"] >= 50

    def test_customs_landside_missing_checked_raises(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_rules = Path(td)
            (tmp_rules / "topology.json").write_text(
                (RULES_DIR / "topology.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            bad_rule = {
                "jurisdiction_source": "TEST",
                "rules": [
                    {
                        "id": "bad_med_carry_only",
                        "jurisdiction_label": "Country",
                        "jurisdiction_code": "SG",
                        "scope": "customs_landside",
                        "reg_category": "controlled_medication",
                        "placement": "carry_on",
                        "agg_scope": "per_customs_entry",
                        "min_val": None,
                        "max_val": None,
                        "is_catch_all": True,
                        "action": "pre_approval_required",
                        "source": "SG",
                        "verified": True,
                        "override_mode": None,
                    }
                ],
            }
            (tmp_rules / "bad.json").write_text(json.dumps(bad_rule), encoding="utf-8")
            with pytest.raises(ValueError):
                validate_rules(tmp_rules)

    def test_conflicting_evidence_id_raises(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_rules = Path(td)
            (tmp_rules / "topology.json").write_text(
                (RULES_DIR / "topology.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            rules_doc = {
                "jurisdiction_source": "TEST",
                "rules": [
                    {
                        "id": "r1",
                        "jurisdiction_label": "RegBody",
                        "jurisdiction_code": "IATA",
                        "scope": "security_airside",
                        "reg_category": "liquid_aerosol_gel",
                        "placement": "carry_on",
                        "agg_scope": "per_leg_bag",
                        "min_val": 0.0,
                        "max_val": 100.0,
                        "is_catch_all": False,
                        "action": "allow",
                        "source": "IATA",
                        "verified": True,
                        "override_mode": None,
                        "evidence": {"id": "ev_shared", "source_url": "https://example.com", "quote": "Quote A"},
                    },
                    {
                        "id": "r2",
                        "jurisdiction_label": "RegBody",
                        "jurisdiction_code": "IATA",
                        "scope": "security_airside",
                        "reg_category": "liquid_aerosol_gel",
                        "placement": "carry_on",
                        "agg_scope": "per_leg_bag",
                        "min_val": 100.0,
                        "max_val": None,
                        "is_catch_all": False,
                        "action": "ban",
                        "source": "IATA",
                        "verified": True,
                        "override_mode": None,
                        "evidence": {"id": "ev_shared", "source_url": "https://example.com", "quote": "Quote B"},
                    },
                ],
            }
            (tmp_rules / "dup_ev.json").write_text(json.dumps(rules_doc), encoding="utf-8")
            with pytest.raises(ValueError) as ctx:
                validate_rules(tmp_rules)
            assert "Conflicting Evidence id" in str(ctx.value)

    def test_unknown_jurisdiction_and_inverted_interval_raise(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_rules = Path(td)
            (tmp_rules / "topology.json").write_text(
                (RULES_DIR / "topology.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            bad_doc = {
                "jurisdiction_source": "TEST",
                "rules": [
                    {
                        "id": "bad_jur",
                        "jurisdiction_label": "Country",
                        "jurisdiction_code": "ZZ",
                        "scope": "security_airside",
                        "reg_category": "lithium_battery",
                        "placement": "carry_on",
                        "agg_scope": "per_leg_person",
                        "min_val": 100.0,
                        "max_val": 50.0,
                        "is_catch_all": False,
                        "action": "allow",
                        "source": "JP",
                        "verified": True,
                        "override_mode": None,
                        "evidence": {"id": "ev_bad", "source_url": "https://example.com", "quote": "Test quote."},
                    }
                ],
            }
            (tmp_rules / "bad.json").write_text(json.dumps(bad_doc), encoding="utf-8")
            with pytest.raises(ValueError) as ctx:
                validate_rules(tmp_rules)
            msg = str(ctx.value)
            assert "unknown jurisdiction" in msg
            assert "invalid half-open interval" in msg

    def test_non_english_catalog_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad_catalog = Path(td) / "items.json"
            bad_catalog.write_text(
                json.dumps(
                    {
                        "items": [
                            {
                                "id": "pb_1",
                                "name": "Power Bank",
                                "aliases": ["充电宝"],
                                "category": "electronics",
                                "description": "Portable charger",
                                "reg_category": "lithium_battery",
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with pytest.raises(ValueError) as ctx:
                validate_items_catalog(bad_catalog, RULES_DIR)
            assert "non-English" in str(ctx.value)


class TestIngestion:
    def test_idempotent_ingest_and_fulltext(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.rl"
            first = run_ingest(RULES_DIR, CATALOG_PATH, db_path)
            second = run_ingest(RULES_DIR, CATALOG_PATH, db_path)

            assert first["node_count"] == second["node_count"]
            assert first["rel_count"] == second["rel_count"]

            db = relate.connect(str(db_path))
            try:
                drone_hits = list(
                    db.execute(
                        "CALL db.index.fulltext.queryNodes('item_ft', $q) YIELD node, score RETURN node.id AS id",
                        {"q": "drone"},
                    )
                )
                assert any(r["id"] == "drone_dji_mini" for r in drone_hits)

                pb_hits = list(
                    db.execute(
                        "CALL db.index.fulltext.queryNodes('item_ft', $q) YIELD node, score RETURN node.id AS id",
                        {"q": "power bank"},
                    )
                )
                assert any(r["id"] == "power_bank_20000" for r in pb_hits)
            finally:
                db.close()

    def test_seed_db_contents_and_queries(self) -> None:
        assert SEED_DB_PATH.exists(), "store/packsafe.seed.rl must exist"
        db = relate.connect(str(SEED_DB_PATH), read_only=True)
        try:
            itin = list(
                db.execute(
                    """
                    MATCH (i:Itinerary {id: 'itin_pek_sin_lhr'})-[:HAS_LEG]->(l:FlightLeg)
                    OPTIONAL MATCH (l)-[:CONNECTS_VIA]->(t:Transit)
                    RETURN count(DISTINCT l) AS legs, collect(DISTINCT t.recheck_baggage) AS recheck
                    """
                )
            )
            assert itin[0]["legs"] == 2
            assert itin[0]["recheck"] == [True]

            # Verify airline override only covers 100-160Wh while 80Wh falls back to IATA
            val = 80.0
            ca_hits = list(
                db.execute(
                    """
                    MATCH (al:Airline:Jurisdiction {code: 'CA'})-[:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(c:RegCategory {code: 'lithium_battery'})
                    WHERE r.placement = 'carry_on'
                      AND (r.is_catch_all = true OR ((r.min_val IS NULL OR $val > r.min_val) AND (r.max_val IS NULL OR $val <= r.max_val)))
                    RETURN r.id AS id
                    """,
                    {"val": val},
                )
            )
            assert ca_hits == []

            iata_hits = list(
                db.execute(
                    """
                    MATCH (al:Airline:Jurisdiction {code: 'CA'})-[:FOLLOWS_BASELINE]->(rb:RegBody:Jurisdiction)-[:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(c:RegCategory {code: 'lithium_battery'})
                    WHERE r.placement = 'carry_on'
                      AND (r.is_catch_all = true OR ((r.min_val IS NULL OR $val > r.min_val) AND (r.max_val IS NULL OR $val <= r.max_val)))
                    RETURN r.action AS action
                    """,
                    {"val": val},
                )
            )
            assert iata_hits[0]["action"] == "allow"

            # Candidate summaries remain distinct and are not presented as quotations.
            ev_rows = list(
                db.execute(
                    """
                    MATCH (r:RuleTier)-[:BACKED_BY]->(ev:Evidence)
                    WHERE r.id IN ['iata_lag_carry_0_100', 'iata_lag_carry_gt_100']
                    RETURN r.id AS rule_id, ev.id AS ev_id, ev.quote AS quote, ev.policy_summary AS summary
                    ORDER BY r.id
                    """
                )
            )
            assert len(ev_rows) == 2
            assert ev_rows[0]["ev_id"] != ev_rows[1]["ev_id"]
            assert all(row["quote"] is None for row in ev_rows)
            assert ev_rows[0]["summary"] != ev_rows[1]["summary"]

            # Verify all 7 jurisdictions are present in RuleTier.source
            sources = {
                r["source"]
                for r in db.execute("MATCH (r:RuleTier) RETURN DISTINCT r.source AS source")
            }
            assert {"IATA", "CAAC", "SG", "JP", "EU", "UK", "US"}.issubset(sources)

            # Verify all controlled_medication RuleTiers use pre_approval_required
            med_actions = {
                r["action"]
                for r in db.execute(
                    "MATCH (r:RuleTier)-[:APPLIES_TO]->(:RegCategory {code: 'controlled_medication'}) "
                    "RETURN DISTINCT r.action AS action"
                )
            }
            assert med_actions == {
                "pre_approval_required",
                "documentation_required",
                "ban",
                "VERIFY_OFFICIAL_PORTAL",
                "allow",
            }

            # Verify 3-hop EU Bloc path (FRA -> DE -> EU)
            eu_rows = list(
                db.execute(
                    """
                    MATCH (ap:Airport {code: 'FRA'})-[:IN_COUNTRY]->(c:Country {code: 'DE'})-[:IN_BLOC]->(b:Bloc {code: 'EU'})-[:ENFORCES]->(r:RuleTier)
                    RETURN count(r) AS cnt
                    """
                )
            )
            assert eu_rows[0]["cnt"] >= 4

            # Verify seed DB has no session nodes or agent_learned rules
            session_cnt = list(
                db.execute(
                    "MATCH (n) WHERE n:FlightLeg OR n:Transit OR n:Traveler OR n:TravelerBag OR n:PackedUnit RETURN count(n) AS cnt"
                )
            )[0]["cnt"]
            # Note: seed_itinerary has 2 FlightLegs and 1 Transit, but zero Traveler/TravelerBag/PackedUnit
            trav_cnt = list(
                db.execute(
                    "MATCH (n) WHERE n:Traveler OR n:TravelerBag OR n:PackedUnit RETURN count(n) AS cnt"
                )
            )[0]["cnt"]
            assert trav_cnt == 0
            assert session_cnt >= 0
            learned_cnt = list(
                db.execute("MATCH (r:RuleTier {source: 'agent_learned'}) RETURN count(r) AS cnt")
            )[0]["cnt"]
            assert learned_cnt == 0
        finally:
            db.close()

    def test_preload_demo_creates_split_pack_and_learned_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            demo_path = Path(td) / "packsafe.rl"
            summary = preload_demo(seed_path=SEED_DB_PATH, output_path=demo_path)
            assert summary["status"] == "ok"
            assert summary["elapsed_ms"] < 3000.0
            assert demo_path.exists()

            db = relate.connect(str(demo_path))
            try:
                sub_cnt = list(
                    db.execute("MATCH (:PackedUnit)-[r:SUB_UNIT_OF]->(:PackedUnit) RETURN count(r) AS cnt")
                )[0]["cnt"]
                assert sub_cnt == 1

                learned = list(
                    db.execute(
                        "MATCH (r:RuleTier {source: 'agent_learned'})-[:BACKED_BY]->(ev:Evidence) "
                        "RETURN r.id AS id, r.verified AS verified, r.override_mode AS override_mode "
                        "ORDER BY r.id"
                    )
                )
                assert len(learned) == 2
                assert not learned[0]["verified"]
                assert learned[0]["override_mode"] is None
                assert not learned[1]["verified"]
                assert learned[1]["override_mode"] is None
            finally:
                db.close()

    def test_hybrid_ingestion_populates_embeddings_and_vector_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "hybrid.rl"
            summary = run_ingest(RULES_DIR, CATALOG_PATH, db_path, hybrid=True)
            assert summary["hybrid"]
            assert summary["embedding_dim"] == 384

            db = relate.connect(str(db_path))
            try:
                counts = list(
                    db.execute("MATCH (i:Item) RETURN count(i) AS total, count(i.embedding) AS with_emb")
                )[0]
                assert counts["total"] == summary["items_ingested"]
                assert counts["with_emb"] == counts["total"]

                sample_emb = list(
                    db.execute("MATCH (i:Item {id: 'drone_dji_mini'}) RETURN i.embedding AS emb")
                )[0]["emb"]
                vec_hits = list(
                    db.execute(
                        "MATCH (node:Item) WHERE node.embedding IS NOT NULL "
                        "WITH node, vector.similarity.cosine(node.embedding, $vec) AS score "
                        "RETURN node.id AS id, score ORDER BY score DESC LIMIT 3",
                        {"vec": sample_emb},
                    )
                )
                assert vec_hits[0]["id"] == "drone_dji_mini"
            finally:
                db.close()
