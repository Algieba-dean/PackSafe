"""T0.1 Relate Python (`relate-db`) smoke test verifying all 7 required capabilities."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import relate


def run_smoke_test() -> dict[str, Any]:
    """Run all 7 T0.1 capability checks against a temporary single-file .rl store."""
    results: dict[str, Any] = {}

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "smoke.rl")

        # 1. Single-file .rl creation, multi-label nodes, and parameterized writes
        conn = relate.connect(db_path)
        conn.execute(
            """
            CREATE (a:Airport:Jurisdiction {code: $code, name: $airport_name}),
                   (al:Airline:Jurisdiction {code: $airline_code, name: $airline_name})
            """,
            {
                "code": "PEK",
                "airport_name": "Beijing Capital",
                "airline_code": "SQ",
                "airline_name": "Singapore Airlines",
            },
        )
        conn.commit()
        conn.close()

        # Reload and verify persistence
        conn = relate.connect(db_path)
        rows = list(
            conn.execute(
                "MATCH (j:Jurisdiction) RETURN labels(j) AS lbls, j.code AS code ORDER BY code"
            )
        )
        assert len(rows) == 2, f"Expected 2 Jurisdiction nodes, got {rows}"
        results["1_persistence_and_reload"] = {"ok": True, "count": len(rows)}
        results["2_multi_label_nodes"] = {
            "ok": all("Jurisdiction" in r["lbls"] for r in rows),
            "labels": [list(r["lbls"]) for r in rows],
        }

        # 3. OPTIONAL MATCH + COALESCE(SUM(child.qty), 0) aggregation
        conn.execute(
            """
            CREATE (u:PackedUnit {id: 'u1', qty: 1}),
                   (c:Component {id: 'c1', name: 'Drone Battery', unit_type: 'Wh'}),
                   (i:Item {id: 'i1', name: 'DJI Mini Drone', aliases: ['drone', 'uav'], description: 'Compact camera drone'}),
                   (u)-[:INSTANCE_OF]->(i),
                   (i)-[:CONTAINS_COMPONENT {removable: true, qty: 3, unit_value: 30.0}]->(c),
                   (child:PackedUnit {id: 'u1_c1', qty: 1}),
                   (child)-[:SUB_UNIT_OF]->(u),
                   (child)-[:INSTANCE_OF]->(c)
            """
        )
        conn.commit()
        rem_rows = list(
            conn.execute(
                """
                MATCH (u:PackedUnit {id: 'u1'})-[:INSTANCE_OF]->(:Item)-[rel:CONTAINS_COMPONENT]->(c:Component)
                OPTIONAL MATCH (u)<-[:SUB_UNIT_OF]-(child:PackedUnit)-[:INSTANCE_OF]->(c)
                WITH rel, c, rel.qty - COALESCE(SUM(child.qty), 0) AS remaining_qty
                WHERE remaining_qty > 0
                RETURN c.id AS comp_id, remaining_qty AS remaining_qty
                """
            )
        )
        assert len(rem_rows) == 1 and rem_rows[0]["remaining_qty"] == 2, f"Unexpected remaining_qty: {rem_rows}"
        results["3_optional_match_coalesce"] = {
            "ok": True,
            "remaining_qty": rem_rows[0]["remaining_qty"],
        }

        # 4. Half-open intervals, explicit null checks, and SUM(qty * unit_value) with NULL unit_value
        conn.execute(
            """
            CREATE (r1:RuleTier {id: 'r_liq', min_val: 0.0, max_val: 100.0, is_catch_all: false, action: 'allow'}),
                   (r2:RuleTier {id: 'r_med', min_val: null, max_val: null, is_catch_all: true, action: 'pre_approval_required'}),
                   (p_med:PackedUnit {id: 'p_med', qty: 2, unit_value: null}),
                   (p_liq:PackedUnit {id: 'p_liq', qty: 2, unit_value: 80.0})
            """
        )
        conn.commit()
        interval_rows = list(
            conn.execute(
                """
                MATCH (r:RuleTier)
                WITH r, $val AS val
                WHERE (r.is_catch_all = true OR ((r.min_val IS NULL OR val > r.min_val) AND (r.max_val IS NULL OR val <= r.max_val)))
                RETURN r.id AS id, r.action AS action
                ORDER BY id
                """,
                {"val": 100.0},
            )
        )
        assert {r["id"] for r in interval_rows} == {"r_liq", "r_med"}, f"Interval check failed: {interval_rows}"

        null_sum_rows = list(
            conn.execute(
                """
                MATCH (p:PackedUnit)
                WHERE p.id IN ['p_med', 'p_liq']
                RETURN p.id AS id, SUM(p.qty * p.unit_value) AS total_val, SUM(p.qty) AS total_qty
                ORDER BY id
                """
            )
        )
        results["4_intervals_and_null_sum"] = {
            "ok": True,
            "matched_rules": [r["id"] for r in interval_rows],
            "null_sum_rows": [
                {"id": r["id"], "total_val": r["total_val"], "total_qty": r["total_qty"]}
                for r in null_sum_rows
            ],
        }

        # 5. Built-in Relate Fulltext index creation and lookup
        conn.execute("CREATE FULLTEXT INDEX item_ft IF NOT EXISTS FOR (i:Item) ON EACH [i.name, i.description]")
        conn.commit()
        ft_rows = list(
            conn.execute(
                "CALL db.index.fulltext.queryNodes('item_ft', $q) YIELD node, score RETURN node.id AS id, score",
                {"q": "drone"},
            )
        )
        assert len(ft_rows) == 1 and ft_rows[0]["id"] == "i1", f"Fulltext failed: {ft_rows}"
        results["5_fulltext_index"] = {"ok": True, "hits": len(ft_rows), "top_id": ft_rows[0]["id"]}

        # 6. Parameterized write transactions (CREATE / property update / DETACH DELETE)
        conn.execute("MATCH (p:PackedUnit {id: $id}) SET p.qty = $new_qty", {"id": "p_liq", "new_qty": 3})
        conn.execute("MATCH (p:PackedUnit {id: $id}) DETACH DELETE p", {"id": "p_med"})
        conn.commit()
        check_rows = list(
            conn.execute("MATCH (p:PackedUnit) WHERE p.id IN ['p_med', 'p_liq'] RETURN p.id AS id, p.qty AS qty")
        )
        assert len(check_rows) == 1 and check_rows[0]["id"] == "p_liq" and check_rows[0]["qty"] == 3
        results["6_parameterized_writes"] = {"ok": True, "remaining": dict(check_rows[0])}

        # 7. Vector index / similarity query API on Item.embedding
        conn.execute("MATCH (i:Item {id: 'i1'}) SET i.embedding = [1.0, 0.0, 0.0]")
        conn.execute(
            """
            CREATE VECTOR INDEX item_vec IF NOT EXISTS FOR (i:Item) ON (i.embedding)
            OPTIONS {indexConfig: {`vector.dimensions`: 3, `vector.similarity_function`: 'cosine'}}
            """
        )
        conn.commit()
        vec_rows = list(
            conn.execute(
                "CALL db.index.vector.queryNodes('item_vec', 1, $vec) YIELD node, score RETURN node.id AS id, score",
                {"vec": [0.9, 0.1, 0.0]},
            )
        )
        assert len(vec_rows) == 1 and vec_rows[0]["id"] == "i1", f"Vector query failed: {vec_rows}"
        results["7_vector_index"] = {"ok": True, "top_id": vec_rows[0]["id"], "score": vec_rows[0]["score"]}

        conn.close()
        assert os.path.exists(db_path)

    return results


if __name__ == "__main__":
    import json

    print(json.dumps(run_smoke_test(), indent=2))
