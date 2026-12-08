"""Neo4j 5.x Cypher compatibility verification for src/engine/queries.json and WASM/Cypher exports.

Supports both offline static/structural compatibility verification (always runs)
and optional live Neo4j 5.x parity execution when NEO4J_URI is set in the environment.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

QUERIES_PATH = Path("src/engine/queries.json")
SEED_CYPHER_PATH = Path("web/seed/packsafe.seed.cypher")


def _check_balanced_delimiters(cypher: str) -> bool:
    stack: list[str] = []
    pairs = {"(": ")", "[": "]", "{": "}"}
    in_single = False
    in_double = False
    escaped = False
    for ch in cypher:
        if escaped:
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            continue
        if in_single or in_double:
            continue
        if ch in pairs:
            stack.append(pairs[ch])
        elif ch in pairs.values():
            if not stack or stack.pop() != ch:
                return False
    return not stack and not in_single and not in_double


def test_queries_json_neo4j_5x_structural_compatibility() -> None:
    """Every Cypher query in src/engine/queries.json must use standard Neo4j 5.x syntax."""
    queries = json.loads(QUERIES_PATH.read_text(encoding="utf-8"))
    assert len(queries) >= 20

    allowed_starts = (
        "MATCH ",
        "OPTIONAL MATCH ",
        "CREATE ",
        "MERGE ",
        "CALL db.index.fulltext.queryNodes(",
        "CALL db.index.vector.queryNodes(",
        "CALL () {",
    )
    for name, cypher in queries.items():
        assert isinstance(cypher, str) and cypher.strip(), f"{name} is empty"
        assert _check_balanced_delimiters(cypher), f"{name} has unbalanced delimiters/quotes"
        assert any(cypher.startswith(prefix) for prefix in allowed_starts), (
            f"{name} does not start with a standard Neo4j 5.x Cypher clause: {cypher[:60]}"
        )
        # Ensure no deprecated Neo4j 3.x/4.x syntax like old start/length(nodes) or bare params {param}
        assert not re.search(r"\bSTART\s+", cypher), f"{name} uses deprecated START clause"
        assert not re.search(r"\{\s*[a-zA-Z_][a-zA-Z0-9_]*\s*\}", cypher), (
            f"{name} uses legacy {{param}} syntax instead of $param"
        )
        # Ensure aggregation functions (SUM/COUNT) are not combined with unprojected
        # property arithmetic (e.g., rel.qty - SUM(child.qty)) in the same WITH/RETURN clause
        for clause in re.split(r"\b(?:WITH|RETURN)\b", cypher)[1:]:
            clause_head = re.split(r"\b(?:WHERE|ORDER\s+BY|MATCH|OPTIONAL\s+MATCH|LIMIT)\b", clause)[0]
            if re.search(r"\bSUM\s*\(", clause_head, re.IGNORECASE):
                assert not re.search(r"(?:rel|u)\.(?:qty|unit_value)\s*[-+*]|[-+*]\s*(?:rel|u)\.(?:qty|unit_value)", clause_head), (
                    f"{name} mixes SUM(...) with property arithmetic in same WITH/RETURN: {clause_head}"
                )


def test_seed_cypher_export_is_standard_cypher() -> None:
    """Verify web/seed/packsafe.seed.cypher exports portable Cypher statements."""
    assert SEED_CYPHER_PATH.exists(), "Missing web/seed/packsafe.seed.cypher"
    lines = [
        ln.strip()
        for ln in SEED_CYPHER_PATH.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("//")
    ]
    assert len(lines) > 100
    for ln in lines[:50]:
        assert _check_balanced_delimiters(ln), f"Unbalanced Cypher line: {ln[:80]}"


def test_neo4j_5x_live_parity() -> None:
    """Optional live Neo4j 5.x parity check when NEO4J_URI is configured."""
    neo4j_uri = os.environ.get("NEO4J_URI")
    if not neo4j_uri:
        pytest.skip("NEO4J_URI not set (offline/local Relate-only mode)")

    neo4j = pytest.importorskip("neo4j")
    user = os.environ.get("NEO4J_USER", "neo4j")
    password = os.environ.get("NEO4J_PASSWORD", "password")
    queries = json.loads(QUERIES_PATH.read_text(encoding="utf-8"))

    driver = neo4j.GraphDatabase.driver(neo4j_uri, auth=(user, password))
    try:
        with driver.session() as session:
            # Verify EXPLAIN succeeds on Neo4j 5.x for core read queries
            for qname in (
                "resolve_item_exact",
                "get_item_components",
                "get_itinerary_legs",
                "get_attached_component_exposures",
                "get_rule_conflicts",
                "check_bag_incompatibilities",
                "check_requires_dependencies",
                "evaluate_itinerary_compliance_graph",
            ):
                session.run(f"EXPLAIN {queries[qname]}").consume()
    finally:
        driver.close()
