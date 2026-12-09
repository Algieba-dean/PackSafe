"""Export a deterministic Cypher hydration script from a Relate .rl store for browser WASM.

Per T0.1 WASM Fallback Plan: @relate/relate-wasm@1.5.0 supports in-memory
RelateDb() and OPFS RelateDb.open('opfs://...'), but does not expose a direct
binary .rl byte-buffer mount API. This script exports all nodes, relationships,
and the Fulltext index from a .rl file into deterministic Cypher statements so
the browser WASM copy has identical graph data and counts.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import relate


def _cypher_literal(val: Any) -> str:
    """Serialize a Python value into a Cypher literal."""
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return repr(val)
    if isinstance(val, list):
        return "[" + ", ".join(_cypher_literal(v) for v in val) + "]"
    if isinstance(val, dict):
        items = ", ".join(f"{k}: {_cypher_literal(v)}" for k, v in sorted(val.items()))
        return "{" + items + "}"
    # String
    return json.dumps(str(val), ensure_ascii=False)


def _props_map(props: dict[str, Any], exclude_keys: set[str] | None = None) -> str:
    """Format a property dictionary as a Cypher map literal."""
    skip = exclude_keys or set()
    parts = [
        f"{k}: {_cypher_literal(v)}"
        for k, v in sorted(props.items())
        if k not in skip and v is not None
    ]
    return "{" + ", ".join(parts) + "}"


def export_rl_to_cypher(db_path: Path, out_path: Path) -> dict[str, int]:
    """Export all nodes and relationships from db_path into a Cypher script at out_path."""
    conn = relate.connect(str(db_path), read_only=True)
    try:
        node_rows = list(
            conn.execute(
                "MATCH (n) RETURN id(n) AS nid, labels(n) AS lbls, properties(n) AS props ORDER BY id(n)"
            )
        )
        rel_rows = list(
            conn.execute(
                "MATCH (a)-[r]->(b) RETURN id(a) AS src, id(b) AS dst, type(r) AS rtype, properties(r) AS props ORDER BY id(r)"
            )
        )
    finally:
        conn.close()

    statements: list[str] = [
        "CREATE INDEX _export_eid_idx IF NOT EXISTS FOR (n:_ExportNode) ON (n.__eid);"
    ]
    # Map internal Relate node id -> deterministic export index
    nid_map: dict[Any, int] = {}
    for idx, row in enumerate(node_rows):
        nid_map[row["nid"]] = idx
        lbls = sorted(str(l) for l in row["lbls"])
        lbl_str = "".join(f":{l}" for l in lbls) + ":_ExportNode"
        props = dict(row["props"] or {})
        props["__eid"] = idx
        # Skip dense vector embeddings in browser WASM seed to keep load < 5s
        props_str = _props_map(props, exclude_keys={"embedding"})
        statements.append(f"CREATE ({lbl_str} {props_str});")

    for row in rel_rows:
        src_eid = nid_map[row["src"]]
        dst_eid = nid_map[row["dst"]]
        rtype = str(row["rtype"])
        props = dict(row["props"] or {})
        props_str = f" {_props_map(props)}" if props else ""
        statements.append(
            f"MATCH (a:_ExportNode {{__eid: {src_eid}}}), (b:_ExportNode {{__eid: {dst_eid}}}) "
            f"CREATE (a)-[:{rtype}{props_str}]->(b);"
        )

    statements.append("MATCH (n:_ExportNode) REMOVE n:_ExportNode, n.__eid;")
    statements.append("DROP INDEX _export_eid_idx IF EXISTS;")
    statements.append(
        "CREATE FULLTEXT INDEX item_ft IF NOT EXISTS FOR (n:Item) ON EACH [n.name, n.description, n.aliases];"
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(statements) + "\n", encoding="utf-8", newline="\r\n")
    return {"nodes": len(node_rows), "relationships": len(rel_rows), "statements": len(statements)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Relate .rl store to Cypher seed for WASM.")
    parser.add_argument("--db", type=Path, default=Path("store/packsafe.seed.rl"))
    parser.add_argument("--out", type=Path, default=Path("web/seed/packsafe.seed.cypher"))
    args = parser.parse_args()
    stats = export_rl_to_cypher(args.db, args.out)
    print(json.dumps({"db": str(args.db), "out": str(args.out), **stats}, indent=2))


if __name__ == "__main__":
    main()
