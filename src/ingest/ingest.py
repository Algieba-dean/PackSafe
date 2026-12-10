"""Idempotent graph ingestion for PackSafe (.rl store)."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import relate

from src.ingest.audit import compute_rules_manifest
from src.ingest.validate_rules import _intervals_overlap, load_all_rules, validate_items_catalog, validate_rules


SCHEMA_PATH = Path("schema.cypher")


def load_schema_statements(schema_path: Path = SCHEMA_PATH) -> list[str]:
    """Load Cypher DDL statements from schema.cypher (ignoring comments and blank lines)."""
    if not schema_path.exists():
        raise FileNotFoundError(f"Schema file not found: {schema_path}")
    lines = [
        ln.strip()
        for ln in schema_path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("//")
    ]
    joined = "\n".join(lines)
    return [stmt.strip() for stmt in joined.split(";") if stmt.strip()]


def ensure_schema(db: relate.connection.Connection, schema_path: Path = SCHEMA_PATH) -> None:
    """Create unique/node-key constraints, ontology invariants, and Fulltext indexes from schema.cypher."""
    # Backfill provenance_tier on any legacy Evidence nodes so ev_tier_nn is idempotent on existing stores.
    db.execute(
        "MATCH (ev:Evidence) WHERE ev.provenance_tier IS NULL SET ev.provenance_tier = 'primary_excerpt'"
    )
    for stmt in load_schema_statements(schema_path):
        db.execute(stmt)


def ingest_topology(db: relate.connection.Connection, topology: dict[str, Any]) -> None:
    """Ingest RegCategory, dual-domain Jurisdictions, and the seed Itinerary."""
    for cat in topology["reg_categories"]:
        db.execute(
            """
            MERGE (c:RegCategory {code: $code})
            SET c.name = $name, c.unit_type = $unit_type
            """,
            cat,
        )

    for rb in topology["reg_bodies"]:
        db.execute(
            """
            MERGE (r:RegBody:Jurisdiction {code: $code})
            SET r.name = $name
            """,
            rb,
        )

    for al in topology["airlines"]:
        db.execute(
            """
            MERGE (a:Airline:Jurisdiction {code: $code})
            SET a.name = $name
            WITH a
            MATCH (rb:RegBody:Jurisdiction {code: $baseline})
            MERGE (a)-[:FOLLOWS_BASELINE]->(rb)
            """,
            al,
        )

    for bl in topology.get("blocs", []):
        db.execute(
            """
            MERGE (b:Bloc:Jurisdiction {code: $code})
            SET b.name = $name
            """,
            bl,
        )

    for ct in topology["countries"]:
        db.execute(
            """
            MERGE (c:Country:Jurisdiction {code: $code})
            SET c.name = $name
            """,
            {"code": ct["code"], "name": ct["name"]},
        )
        if ct.get("bloc_code"):
            db.execute(
                """
                MATCH (c:Country:Jurisdiction {code: $country_code})
                MATCH (b:Bloc:Jurisdiction {code: $bloc_code})
                MERGE (c)-[:IN_BLOC]->(b)
                """,
                {"country_code": ct["code"], "bloc_code": ct["bloc_code"]},
            )

    for ap in topology["airports"]:
        db.execute(
            """
            MERGE (a:Airport:Jurisdiction {code: $code})
            SET a.name = $name
            WITH a
            MATCH (c:Country:Jurisdiction {code: $country_code})
            MERGE (a)-[:IN_COUNTRY]->(c)
            """,
            ap,
        )

    # Seed itinerary (idempotent via clearing prior FlightLeg/Transit for this itinerary id)
    itin = topology.get("seed_itinerary")
    if itin:
        db.execute(
            """
            MATCH (i:Itinerary {id: $id})-[:HAS_LEG]->(l:FlightLeg)
            OPTIONAL MATCH (l)-[:CONNECTS_VIA]->(t:Transit)
            DETACH DELETE t, l
            """,
            {"id": itin["id"]},
        )
        db.execute(
            """
            MERGE (i:Itinerary {id: $id})
            SET i.name = $name
            """,
            {"id": itin["id"], "name": itin["name"]},
        )
        for leg in itin["legs"]:
            db.execute(
                """
                MATCH (i:Itinerary {id: $itin_id})
                MATCH (dep:Airport {code: $departs})
                MATCH (arr:Airport {code: $arrives})
                MATCH (al:Airline {code: $airline})
                CREATE (l:FlightLeg {id: $id, leg_order: $leg_order, flight_no: $flight_no})
                CREATE (i)-[:HAS_LEG]->(l)
                CREATE (l)-[:DEPARTS]->(dep)
                CREATE (l)-[:ARRIVES]->(arr)
                CREATE (l)-[:OPERATED_BY]->(al)
                """,
                {
                    "itin_id": itin["id"],
                    "id": leg["id"],
                    "leg_order": leg["leg_order"],
                    "flight_no": leg["flight_no"],
                    "departs": leg["departs"],
                    "arrives": leg["arrives"],
                    "airline": leg["airline"],
                },
            )
        for tr in itin.get("transits", []):
            db.execute(
                """
                MATCH (l1:FlightLeg {id: $from_leg_id})
                MATCH (l2:FlightLeg {id: $to_leg_id})
                MATCH (ap:Airport {code: $airport})
                CREATE (t:Transit {id: $id, mode: $mode, recheck_baggage: $recheck_baggage})
                CREATE (l1)-[:CONNECTS_VIA]->(t)
                CREATE (t)-[:NEXT_LEG]->(l2)
                CREATE (t)-[:AT_AIRPORT]->(ap)
                """,
                tr,
            )


def ingest_rules(db: relate.connection.Connection, rules: list[dict[str, Any]]) -> int:
    """Ingest RuleTier nodes, Evidence, freshness metadata, and CONFLICTS_WITH edges."""
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for rule in rules:
        j_label = rule["jurisdiction_label"]
        if j_label not in {"RegBody", "Airline", "Country", "Airport", "Bloc"}:
            raise ValueError(f"Unsupported jurisdiction_label: {j_label}")

        ev = rule.get("evidence") or {}
        if ev.get("id"):
            previous = list(db.execute(
                "MATCH (r:RuleTier {id:$rule_id})-[:BACKED_BY]->(e:Evidence) RETURN e.id AS id",
                {"rule_id": rule["id"]},
            ))
            if any(row["id"] != ev["id"] for row in previous):
                raise ValueError(
                    f"Rule {rule['id']} already has different linked evidence; "
                    "rebuild a fresh seed rather than silently replacing it."
                )
        canonical_payload = json.dumps({k: v for k, v in rule.items() if k != "_file"}, sort_keys=True)
        content_sha256 = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
        effective_from = rule.get("effective_from") or ev.get("effective_date")
        source_url = rule.get("source_url") or ev.get("source_url") or ""

        db.execute(
            f"""
            MATCH (j:{j_label}:Jurisdiction {{code: $jurisdiction_code}})
            MATCH (cat:RegCategory {{code: $reg_category}})
            MERGE (r:RuleTier {{id: $id}})
            SET r.placement = $placement,
                r.agg_scope = $agg_scope,
                r.min_val = $min_val,
                r.max_val = $max_val,
                r.is_catch_all = $is_catch_all,
                r.battery_state = $battery_state,
                r.drug_schedule = $drug_schedule,
                r.action = $action,
                r.max_qty_per_person = $max_qty_per_person,
                r.qty_exceed_action = $qty_exceed_action,
                r.aggregate_spares_across_tiers = $aggregate_spares_across_tiers,
                r.aggregate_spares_in_tier = $aggregate_spares_in_tier,
                r.max_agg_val = $max_agg_val,
                r.source = $source,
                r.verified = $verified,
                r.override_mode = $override_mode,
                r.notes = $notes,
                r.effective_from = $effective_from,
                r.item_subtype = $item_subtype,
                r.substance_class = $substance_class,
                r.liquid_profile = $liquid_profile,
                r.liquid_item_id = $liquid_item_id,
                r.liquid_item_group = $liquid_item_group,
                r.liquid_container_type = $liquid_container_type,
                r.liquid_capacity_min_ml = $liquid_capacity_min_ml,
                r.liquid_capacity_max_ml = $liquid_capacity_max_ml,
                r.allowed_terminals = $allowed_terminals,
                r.interpretation = $interpretation,
                r.source_url = $source_url,
                r.fetched_at = CASE WHEN r.content_sha256 = $content_sha256 THEN r.fetched_at ELSE $fetched_at END,
                r.content_sha256 = $content_sha256
            MERGE (j)-[e:ENFORCES]->(r)
            SET e.scope = $scope
            MERGE (r)-[:APPLIES_TO]->(cat)
            """,
            {
                "id": rule["id"],
                "jurisdiction_code": rule["jurisdiction_code"],
                "reg_category": rule["reg_category"],
                "scope": rule["scope"],
                "placement": rule["placement"],
                "agg_scope": rule["agg_scope"],
                "min_val": rule.get("min_val"),
                "max_val": rule.get("max_val"),
                "is_catch_all": bool(rule.get("is_catch_all", False)),
                "battery_state": rule.get("battery_state"),
                "drug_schedule": rule.get("drug_schedule"),
                "action": rule["action"],
                "max_qty_per_person": rule.get("max_qty_per_person"),
                "qty_exceed_action": rule.get("qty_exceed_action"),
                "aggregate_spares_across_tiers": bool(rule.get("aggregate_spares_across_tiers", False)),
                "aggregate_spares_in_tier": bool(rule.get("aggregate_spares_in_tier", False)),
                "max_agg_val": rule.get("max_agg_val"),
                "source": rule["source"],
                "verified": bool(rule.get("verified", True)),
                "override_mode": rule.get("override_mode"),
                "notes": rule.get("notes", ""),
                "effective_from": effective_from,
                "item_subtype": rule.get("item_subtype"),
                "substance_class": rule.get("substance_class"),
                "liquid_profile": rule.get("liquid_profile"),
                "liquid_item_id": rule.get("liquid_item_id"),
                "liquid_item_group": rule.get("liquid_item_group"),
                "liquid_container_type": rule.get("liquid_container_type"),
                "liquid_capacity_min_ml": rule.get("liquid_capacity_min_ml"),
                "liquid_capacity_max_ml": rule.get("liquid_capacity_max_ml"),
                "allowed_terminals": rule.get("allowed_terminals"),
                "interpretation": rule.get("interpretation") or ev.get("interpretation"),
                "source_url": source_url,
                "fetched_at": fetched_at,
                "content_sha256": content_sha256,
            },
        )

        if ev:
            db.execute(
                """
                MATCH (r:RuleTier {id: $rule_id})
                MERGE (ev:Evidence {id: $ev_id})
                SET ev.source_url = $source_url,
                    ev.quote = $quote,
                    ev.exact_quote = $exact_quote,
                    ev.policy_summary = $policy_summary,
                    ev.effective_date = $effective_date,
                    ev.last_checked_at = $last_checked_at,
                    ev.provenance_tier = $provenance_tier,
                    ev.publisher = $publisher,
                    ev.quote_locator = $quote_locator,
                    ev.verification_status = $verification_status,
                    ev.date_basis = $date_basis,
                    ev.retrieved_at = $retrieved_at,
                    ev.snapshot_sha256 = $snapshot_sha256,
                    ev.reviewed_by = $reviewed_by,
                    ev.reviewed_at = $reviewed_at,
                    ev.review_method = $review_method,
                    ev.learned_at = $learned_at
                MERGE (r)-[:BACKED_BY]->(ev)
                """,
                {
                    "rule_id": rule["id"],
                    "ev_id": ev["id"],
                    "source_url": ev["source_url"],
                    "quote": ev["quote"],
                    "exact_quote": ev.get("exact_quote"),
                    "policy_summary": ev.get("policy_summary"),
                    "effective_date": ev.get("effective_date"),
                    "last_checked_at": ev.get("last_checked_at"),
                    "provenance_tier": ev.get("provenance_tier", "primary_excerpt"),
                    "publisher": ev.get("publisher"),
                    "quote_locator": ev.get("quote_locator"),
                    "verification_status": ev.get("verification_status") or "needs_review",
                    "date_basis": ev.get("date_basis"),
                    "retrieved_at": ev.get("retrieved_at"),
                    "snapshot_sha256": ev.get("snapshot_sha256"),
                    "reviewed_by": ev.get("reviewed_by"),
                    "reviewed_at": ev.get("reviewed_at"),
                    "review_method": ev.get("review_method"),
                    "learned_at": ev.get("learned_at", "2026-12-07T00:00:00Z"),
                },
            )

    # Link conflicting RuleTiers across jurisdictions for the same category + placement
    by_cat_place: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rule in rules:
        by_cat_place.setdefault((rule["reg_category"], rule["placement"]), []).append(rule)
    for group in by_cat_place.values():
        n = len(group)
        for i in range(n):
            for j in range(i + 1, n):
                r1, r2 = group[i], group[j]
                # Scoped liquid rules use container facts and terminal rather
                # than the generic unit-value interval; overlap is unproven.
                if r1.get("liquid_profile") or r2.get("liquid_profile"):
                    continue
                if r1["jurisdiction_code"] == r2["jurisdiction_code"]:
                    continue
                if r1["action"] == r2["action"]:
                    continue
                if _intervals_overlap(r1, r2):
                    db.execute(
                        """
                        MATCH (a:RuleTier {id: $id1}), (b:RuleTier {id: $id2})
                        MERGE (a)-[:CONFLICTS_WITH {reason: $reason}]->(b)
                        """,
                        {
                            "id1": r1["id"],
                            "id2": r2["id"],
                            "reason": f"{r1['jurisdiction_code']}:{r1['action']} vs {r2['jurisdiction_code']}:{r2['action']}",
                        },
                    )
    return len(rules)


def ingest_items(db: relate.connection.Connection, items: list[dict[str, Any]]) -> int:
    """Ingest Item nodes, Component nodes, and category links."""
    for item in items:
        if not item.get("components"):
            existing_categories = list(db.execute(
                "MATCH (i:Item {id:$id})-[:TRIGGERS_CATEGORY]->(cat:RegCategory) RETURN cat.code AS code",
                {"id": item["id"]},
            ))
            if any(row["code"] != item["reg_category"] for row in existing_categories):
                raise ValueError(
                    f"Item {item['id']} has an existing category different from the catalog; "
                    "rebuild a new store rather than retaining stale category links."
                )
        aliases = item.get("aliases", [])
        aliases_text = ", ".join(aliases)
        db.execute(
            """
            MERGE (i:Item {id: $id})
            SET i.name = $name,
                i.aliases = $aliases,
                i.aliases_text = $aliases_text,
                i.category = $category,
                i.description = $description,
                i.default_unit_value = $default_unit_value,
                i.source = $source,
                i.verified = $verified,
                i.battery_state = $battery_state,
                i.liquid_kind = $liquid_kind,
                i.drug_schedule = $drug_schedule
            """,
            {
                "id": item["id"],
                "name": item["name"],
                "aliases": aliases,
                "aliases_text": aliases_text,
                "category": item["category"],
                "description": item["description"],
                "default_unit_value": item.get("default_unit_value"),
                "source": item.get("source", "catalog_baseline"),
                "verified": bool(item.get("verified", True)),
                "battery_state": item.get("battery_state") or ("spare" if item.get("reg_category") == "lithium_battery" else None),
                "liquid_kind": item.get("liquid_kind"),
                "drug_schedule": item.get("drug_schedule"),
            },
        )

        components = item.get("components")
        if components:
            for comp in components:
                db.execute(
                    """
                    MATCH (i:Item {id: $item_id})
                    MATCH (cat:RegCategory {code: $reg_category})
                    MERGE (c:Component {id: $comp_id})
                    SET c.name = $comp_name,
                        c.unit_type = $unit_type
                    MERGE (i)-[rel:CONTAINS_COMPONENT]->(c)
                    SET rel.removable = $removable,
                        rel.qty = $qty,
                        rel.unit_value = $unit_value,
                        rel.battery_state = $battery_state
                    MERGE (c)-[:TRIGGERS_CATEGORY]->(cat)
                    """,
                    {
                        "item_id": item["id"],
                        "reg_category": comp["reg_category"],
                        "comp_id": comp["id"],
                        "comp_name": comp["name"],
                        "unit_type": comp["unit_type"],
                        "removable": bool(comp["removable"]),
                        "qty": int(comp["qty"]),
                        "unit_value": comp.get("unit_value"),
                        "battery_state": comp.get("battery_state") or ("installed" if comp["reg_category"] == "lithium_battery" else None),
                    },
                )
                if comp["reg_category"] == "lithium_battery":
                    db.execute(
                        """
                        MATCH (i:Item {id: $item_id}), (c:Component {id: $comp_id})
                        MERGE (i)-[req:REQUIRES]->(c)
                        SET req.reason = $reason
                        """,
                        {
                            "item_id": item["id"],
                            "comp_id": comp["id"],
                            "reason": "Flight/device battery required for operation; dropping the battery renders the host item inoperable.",
                        },
                    )
        else:
            db.execute(
                """
                MATCH (i:Item {id: $item_id})
                MATCH (cat:RegCategory {code: $reg_category})
                MERGE (i)-[:TRIGGERS_CATEGORY]->(cat)
                """,
                {
                    "item_id": item["id"],
                    "reg_category": item["reg_category"],
                },
            )

        # Explicit cross-item/category co-location constraints only (never auto-inferred from item names).
        # Unbacked constraints default to constraint_type='advisory' and never emit an official ban.
        incompat_specs = list(item.get("incompatibilities") or [])
        for inc_rc in item.get("incompatible_reg_categories") or []:
            incompat_specs.append({"reg_category": inc_rc, "constraint_type": "advisory"})
        for spec in incompat_specs:
            inc_rc = spec["reg_category"]
            ctype = str(spec.get("constraint_type") or "advisory")
            if ctype not in {"official_rule", "user_preference", "synthetic_demo", "advisory"}:
                ctype = "advisory"
            db.execute(
                """
                MATCH (i:Item {id: $item_id}), (rc:RegCategory {code: $rc_code})
                MERGE (i)-[inc:INCOMPATIBLE_WITH]->(rc)
                SET inc.constraint_type = $constraint_type,
                    inc.reason = $reason,
                    inc.evidence_id = $evidence_id,
                    inc.source_url = $source_url,
                    inc.jurisdiction_code = $jurisdiction_code,
                    inc.effective_date = $effective_date,
                    inc.scope = $scope
                """,
                {
                    "item_id": item["id"],
                    "rc_code": inc_rc,
                    "constraint_type": ctype,
                    "reason": spec.get("reason")
                    or (
                        f"Co-packing advisory: '{item['name']}' and {inc_rc} items in the same bag "
                        f"is flagged as {ctype} (not an official prohibition unless backed by primary-source evidence)."
                    ),
                    "evidence_id": spec.get("evidence_id"),
                    "source_url": spec.get("source_url"),
                    "jurisdiction_code": spec.get("jurisdiction_code"),
                    "effective_date": spec.get("effective_date"),
                    "scope": spec.get("scope"),
                },
            )
    return len(items)


def ingest_item_embeddings(
    db: relate.connection.Connection,
    items: list[dict[str, Any]],
    model_name: str = "BAAI/bge-small-en-v1.5",
) -> int:
    """Compute and store fastembed embeddings on :Item nodes and create vector index."""
    if not items:
        return 0

    from fastembed import TextEmbedding

    model = TextEmbedding(model_name=model_name)
    texts = [
        f"{item['name']} | {', '.join(item.get('aliases', []))} | {item['description']}"
        for item in items
    ]
    embeddings = [vec.tolist() for vec in model.embed(texts)]
    dim = len(embeddings[0])

    db.execute(
        """
        UNWIND $rows AS row
        MATCH (i:Item {id: row.id})
        SET i.embedding = row.embedding
        """,
        {"rows": [{"id": item["id"], "embedding": emb} for item, emb in zip(items, embeddings)]},
    )
    return dim


def run_ingest(
    rules_dir: Path,
    catalog_path: Path,
    output_db_path: Path,
    *,
    hybrid: bool = False,
    embedding_model: str = "BAAI/bge-small-en-v1.5",
) -> dict[str, Any]:
    """Validate and ingest rules + items into a Relate .rl database."""
    t0 = time.perf_counter()

    rule_stats = validate_rules(rules_dir)
    item_stats = validate_items_catalog(catalog_path, rules_dir)

    topology = json.loads((rules_dir / "topology.json").read_text(encoding="utf-8"))
    rules = load_all_rules(rules_dir)
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    items = catalog["items"]

    output_db_path.parent.mkdir(parents=True, exist_ok=True)
    manifest = compute_rules_manifest(rules_dir, catalog_path)
    db = relate.connect(str(output_db_path))
    db.autocommit = False
    embedding_dim: int | None = None
    try:
        ensure_schema(db)
        ingest_topology(db, topology)
        rule_count = ingest_rules(db, rules)
        item_count = ingest_items(db, items)
        if hybrid:
            embedding_dim = ingest_item_embeddings(db, items, model_name=embedding_model)
        db.execute(
            """
            MERGE (m:StoreManifest {id: 'packsafe_manifest'})
            SET m.rules_sha256 = $rules_sha256,
                m.catalog_sha256 = $catalog_sha256,
                m.aggregate_sha256 = $aggregate_sha256,
                m.built_at = $built_at
            """,
            {
                "rules_sha256": manifest["rules_sha256"],
                "catalog_sha256": manifest["catalog_sha256"],
                "aggregate_sha256": manifest["aggregate_sha256"],
                "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        )
        db.commit()

        node_count = list(db.execute("MATCH (n) RETURN count(n) AS cnt"))[0]["cnt"]
        rel_count = list(db.execute("MATCH ()-[r]->() RETURN count(r) AS cnt"))[0]["cnt"]
    finally:
        db.close()

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "db_path": str(output_db_path),
        "elapsed_ms": elapsed_ms,
        "hybrid": hybrid,
        "embedding_dim": embedding_dim,
        "rules_ingested": rule_count,
        "items_ingested": item_count,
        "node_count": node_count,
        "rel_count": rel_count,
        "validation": {
            "rules": rule_stats,
            "items": item_stats,
        },
    }
