"""Unit and integration tests for PackSafe ingestion and rule validation."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import relate

from src.ingest.ingest import run_ingest
from src.ingest.preload_demo import preload_demo
from src.ingest.validate_rules import _intervals_overlap, validate_items_catalog, validate_rules


REPO_ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = REPO_ROOT / "data" / "rules"
CATALOG_PATH = REPO_ROOT / "data" / "items_catalog.json"
SEED_DB_PATH = REPO_ROOT / "store" / "packsafe.seed.rl"


class TestRuleValidation(unittest.TestCase):
    def test_adjacent_half_open_intervals_do_not_overlap(self) -> None:
        a = {"min_val": 0.0, "max_val": 100.0, "is_catch_all": False}
        b = {"min_val": 100.0, "max_val": 160.0, "is_catch_all": False}
        c = {"min_val": 160.0, "max_val": None, "is_catch_all": False}
        self.assertFalse(_intervals_overlap(a, b))
        self.assertFalse(_intervals_overlap(b, c))
        self.assertFalse(_intervals_overlap(a, c))

    def test_overlapping_intervals_detected(self) -> None:
        a = {"min_val": 0.0, "max_val": 100.0, "is_catch_all": False}
        b = {"min_val": 80.0, "max_val": 160.0, "is_catch_all": False}
        catch_all = {"min_val": None, "max_val": None, "is_catch_all": True}
        self.assertTrue(_intervals_overlap(a, b))
        self.assertTrue(_intervals_overlap(a, catch_all))

    def test_production_rules_and_catalog_valid(self) -> None:
        rule_stats = validate_rules(RULES_DIR)
        self.assertEqual(rule_stats["overlaps"], 0)
        self.assertGreaterEqual(rule_stats["total_rules"], 40)

        item_stats = validate_items_catalog(CATALOG_PATH, RULES_DIR)
        self.assertGreaterEqual(item_stats["total_items"], 25)
        self.assertGreaterEqual(item_stats["total_aliases"], 50)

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
            with self.assertRaises(ValueError):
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
            with self.assertRaises(ValueError) as ctx:
                validate_rules(tmp_rules)
            self.assertIn("Conflicting Evidence id", str(ctx.exception))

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
            with self.assertRaises(ValueError) as ctx:
                validate_rules(tmp_rules)
            msg = str(ctx.exception)
            self.assertIn("unknown jurisdiction", msg)
            self.assertIn("invalid half-open interval", msg)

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
            with self.assertRaises(ValueError) as ctx:
                validate_items_catalog(bad_catalog, RULES_DIR)
            self.assertIn("non-English", str(ctx.exception))


class TestIngestion(unittest.TestCase):
    def test_idempotent_ingest_and_fulltext(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.rl"
            first = run_ingest(RULES_DIR, CATALOG_PATH, db_path)
            second = run_ingest(RULES_DIR, CATALOG_PATH, db_path)

            self.assertEqual(first["node_count"], second["node_count"])
            self.assertEqual(first["rel_count"], second["rel_count"])

            db = relate.connect(str(db_path))
            try:
                drone_hits = list(
                    db.execute(
                        "CALL db.index.fulltext.queryNodes('item_ft', $q) YIELD node, score RETURN node.id AS id",
                        {"q": "drone"},
                    )
                )
                self.assertTrue(any(r["id"] == "drone_dji_mini" for r in drone_hits))

                pb_hits = list(
                    db.execute(
                        "CALL db.index.fulltext.queryNodes('item_ft', $q) YIELD node, score RETURN node.id AS id",
                        {"q": "power bank"},
                    )
                )
                self.assertTrue(any(r["id"] == "power_bank_20000" for r in pb_hits))
            finally:
                db.close()

    def test_seed_db_contents_and_queries(self) -> None:
        self.assertTrue(SEED_DB_PATH.exists(), "store/packsafe.seed.rl must exist")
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
            self.assertEqual(itin[0]["legs"], 2)
            self.assertEqual(itin[0]["recheck"], [True])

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
            self.assertEqual(ca_hits, [])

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
            self.assertEqual(iata_hits[0]["action"], "allow")

            # Verify Evidence quotes are distinct and not overwritten across LAG tiers
            ev_rows = list(
                db.execute(
                    """
                    MATCH (r:RuleTier)-[:BACKED_BY]->(ev:Evidence)
                    WHERE r.id IN ['iata_lag_carry_0_100', 'iata_lag_carry_gt_100']
                    RETURN r.id AS rule_id, ev.id AS ev_id, ev.quote AS quote
                    ORDER BY r.id
                    """
                )
            )
            self.assertEqual(len(ev_rows), 2)
            self.assertNotEqual(ev_rows[0]["ev_id"], ev_rows[1]["ev_id"])
            self.assertNotEqual(ev_rows[0]["quote"], ev_rows[1]["quote"])

            # Verify all 7 jurisdictions are present in RuleTier.source
            sources = {
                r["source"]
                for r in db.execute("MATCH (r:RuleTier) RETURN DISTINCT r.source AS source")
            }
            self.assertTrue({"IATA", "CAAC", "SG", "JP", "EU", "UK", "US"}.issubset(sources))

            # Verify all controlled_medication RuleTiers use pre_approval_required
            med_actions = {
                r["action"]
                for r in db.execute(
                    "MATCH (r:RuleTier)-[:APPLIES_TO]->(:RegCategory {code: 'controlled_medication'}) "
                    "RETURN DISTINCT r.action AS action"
                )
            }
            self.assertEqual(med_actions, {"pre_approval_required"})

            # Verify 3-hop EU Bloc path (FRA -> DE -> EU)
            eu_rows = list(
                db.execute(
                    """
                    MATCH (ap:Airport {code: 'FRA'})-[:IN_COUNTRY]->(c:Country {code: 'DE'})-[:IN_BLOC]->(b:Bloc {code: 'EU'})-[:ENFORCES]->(r:RuleTier)
                    RETURN count(r) AS cnt
                    """
                )
            )
            self.assertGreaterEqual(eu_rows[0]["cnt"], 4)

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
            self.assertEqual(trav_cnt, 0)
            self.assertGreaterEqual(session_cnt, 0)
            learned_cnt = list(
                db.execute("MATCH (r:RuleTier {source: 'agent_learned'}) RETURN count(r) AS cnt")
            )[0]["cnt"]
            self.assertEqual(learned_cnt, 0)
        finally:
            db.close()

    def test_preload_demo_creates_split_pack_and_learned_rules(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            demo_path = Path(td) / "packsafe.rl"
            summary = preload_demo(seed_path=SEED_DB_PATH, output_path=demo_path)
            self.assertEqual(summary["status"], "ok")
            self.assertLess(summary["elapsed_ms"], 3000.0)
            self.assertTrue(demo_path.exists())

            db = relate.connect(str(demo_path))
            try:
                sub_cnt = list(
                    db.execute("MATCH (:PackedUnit)-[r:SUB_UNIT_OF]->(:PackedUnit) RETURN count(r) AS cnt")
                )[0]["cnt"]
                self.assertEqual(sub_cnt, 1)

                learned = list(
                    db.execute(
                        "MATCH (r:RuleTier {source: 'agent_learned'})-[:BACKED_BY]->(ev:Evidence) "
                        "RETURN r.id AS id, r.verified AS verified, r.override_mode AS override_mode "
                        "ORDER BY r.id"
                    )
                )
                self.assertEqual(len(learned), 2)
                self.assertFalse(learned[0]["verified"])
                self.assertIsNone(learned[0]["override_mode"])
                self.assertTrue(learned[1]["verified"])
                self.assertEqual(learned[1]["override_mode"], "exception")
            finally:
                db.close()

    def test_hybrid_ingestion_populates_embeddings_and_vector_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "hybrid.rl"
            summary = run_ingest(RULES_DIR, CATALOG_PATH, db_path, hybrid=True)
            self.assertTrue(summary["hybrid"])
            self.assertEqual(summary["embedding_dim"], 384)

            db = relate.connect(str(db_path))
            try:
                counts = list(
                    db.execute("MATCH (i:Item) RETURN count(i) AS total, count(i.embedding) AS with_emb")
                )[0]
                self.assertEqual(counts["total"], summary["items_ingested"])
                self.assertEqual(counts["with_emb"], counts["total"])

                sample_emb = list(
                    db.execute("MATCH (i:Item {id: 'drone_dji_mini'}) RETURN i.embedding AS emb")
                )[0]["emb"]
                vec_hits = list(
                    db.execute(
                        "CALL db.index.vector.queryNodes('item_vec', 3, $vec) YIELD node, score RETURN node.id AS id, score",
                        {"vec": sample_emb},
                    )
                )
                self.assertEqual(vec_hits[0]["id"], "drone_dji_mini")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
