"""Rule freshness verification (sync --dry-run) and knowledge graph audit (audit-rules)."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import relate

from src.ingest.validate_rules import load_all_rules


def compute_file_sha256(path: Path) -> str:
    """Compute hex SHA-256 of a file's UTF-8 bytes (normalized LF for cross-OS consistency)."""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_rules_manifest(rules_dir: Path, catalog_path: Path) -> dict[str, Any]:
    """Compute per-file and aggregate SHA-256 hashes for data/rules/*.json and items_catalog.json."""
    files: dict[str, str] = {}
    for p in sorted(rules_dir.glob("*.json")):
        files[f"rules/{p.name}"] = compute_file_sha256(p)
    files["items_catalog.json"] = compute_file_sha256(catalog_path)

    agg_hasher = hashlib.sha256()
    for rel_path, digest in sorted(files.items()):
        agg_hasher.update(f"{rel_path}:{digest}\n".encode("utf-8"))

    rules_hasher = hashlib.sha256()
    for rel_path, digest in sorted(files.items()):
        if rel_path.startswith("rules/"):
            rules_hasher.update(f"{rel_path}:{digest}\n".encode("utf-8"))

    return {
        "aggregate_sha256": agg_hasher.hexdigest(),
        "rules_sha256": rules_hasher.hexdigest(),
        "catalog_sha256": files["items_catalog.json"],
        "files": files,
    }


def check_sync_status(
    db_path: Path,
    rules_dir: Path = Path("data/rules"),
    catalog_path: Path = Path("data/items_catalog.json"),
    dry_run: bool = True,
) -> dict[str, Any]:
    """Check whether .rl StoreManifest matches current data/rules/*.json and items_catalog.json."""
    manifest = compute_rules_manifest(rules_dir, catalog_path)
    if not db_path.exists():
        return {
            "in_sync": False,
            "dry_run": dry_run,
            "reason": f"Store not found at {db_path}",
            "disk": manifest,
            "store": None,
        }

    conn = relate.connect(str(db_path), read_only=True)
    try:
        rows = list(
            conn.execute(
                "MATCH (m:StoreManifest {id: 'packsafe_manifest'}) "
                "RETURN m.rules_sha256 AS rules_sha256, m.catalog_sha256 AS catalog_sha256, "
                "m.aggregate_sha256 AS aggregate_sha256, m.built_at AS built_at"
            )
        )
    finally:
        conn.close()

    store_info = dict(rows[0]) if rows else None
    in_sync = bool(
        store_info
        and store_info.get("rules_sha256") == manifest["rules_sha256"]
        and store_info.get("catalog_sha256") == manifest["catalog_sha256"]
    )
    return {
        "in_sync": in_sync,
        "dry_run": dry_run,
        "db_path": str(db_path),
        "disk": manifest,
        "store": store_info,
    }


def audit_rules(
    db_path: Path,
    *,
    max_age_days: int = 365,
    reference_date: str | None = None,
) -> dict[str, Any]:
    """Audit RuleTier coverage, evidence provenance, verification status, and check/effective dates separately."""
    ref_day = date.fromisoformat(reference_date) if reference_date else date.today()
    conn = relate.connect(str(db_path), read_only=True)
    try:
        missing_evidence = list(
            conn.execute(
                "MATCH (j:Jurisdiction)-[:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(rc:RegCategory) "
                "WHERE NOT (r)-[:BACKED_BY]->(:Evidence) "
                "RETURN r.id AS rule_id, r.verified AS rule_verified, j.code AS jurisdiction, rc.code AS category"
            )
        )
        unverified_rules = list(
            conn.execute(
                "MATCH (j:Jurisdiction)-[:ENFORCES]->(r:RuleTier)-[:APPLIES_TO]->(rc:RegCategory) "
                "WHERE r.verified = false "
                "OPTIONAL MATCH (r)-[:BACKED_BY]->(ev:Evidence) "
                "RETURN r.id AS rule_id, j.code AS jurisdiction, rc.code AS category, r.source AS source, "
                "ev.id AS evidence_id, ev.provenance_tier AS provenance_tier, "
                "ev.effective_date AS effective_date, ev.last_checked_at AS last_checked_at"
            )
        )
        all_ev_rows = list(
            conn.execute(
                "MATCH (j:Jurisdiction)-[:ENFORCES]->(r:RuleTier)-[:BACKED_BY]->(ev:Evidence) "
                "RETURN r.id AS rule_id, r.verified AS rule_verified, j.code AS jurisdiction, ev.id AS evidence_id, "
                "ev.effective_date AS effective_date, ev.last_checked_at AS last_checked_at, "
                "ev.source_url AS source_url, ev.quote AS quote, ev.provenance_tier AS provenance_tier, "
                "ev.publisher AS publisher, ev.quote_locator AS quote_locator, "
                "ev.exact_quote AS exact_quote, ev.policy_summary AS policy_summary, "
                "ev.verification_status AS verification_status"
            )
        )
        provenance_tier_counts: dict[str, int] = {}
        for row in all_ev_rows:
            tier = str(row.get("provenance_tier") or "missing")
            provenance_tier_counts[tier] = provenance_tier_counts.get(tier, 0) + 1

        primary_without_exact_quote = [
            {
                "rule_id": row.get("rule_id"),
                "evidence_id": row.get("evidence_id"),
                "jurisdiction": row.get("jurisdiction"),
            }
            for row in all_ev_rows
            if row.get("provenance_tier") == "primary_excerpt"
            and not str(row.get("exact_quote") or "").strip()
        ]

        def _is_valid_evidence_row(row: dict[str, Any]) -> bool:
            has_core = bool(
                row.get("source_url")
                and str(row["source_url"]).strip()
                and (str(row.get("quote") or "").strip() or str(row.get("policy_summary") or "").strip())
                and row.get("effective_date")
                and str(row["effective_date"]).strip()
            )
            if not has_core:
                return False
            tier = row.get("provenance_tier")
            verified = row.get("rule_verified")
            if verified is True:
                return (tier in {"primary_excerpt", "verified_exception"}
                        and bool(str(row.get("exact_quote") or "").strip())
                        and row.get("verification_status") == "verbatim_verified")
            return tier in {"primary_excerpt", "baseline_template", "verified_exception", "candidate_submission"}

        invalid_evidence = [dict(row) for row in all_ev_rows if not _is_valid_evidence_row(row)]
        formal_invalid_evidence = [row for row in invalid_evidence if row.get("rule_verified") is True]
        candidate_marked_verified = [
            dict(row)
            for row in all_ev_rows
            if row.get("provenance_tier") == "candidate_submission" and row.get("rule_verified") is True
        ]

        # Countries that have no direct rules AND no bloc rules (only covered by IATA airside)
        countries_without_customs = list(
            conn.execute(
                "MATCH (c:Country) "
                "WHERE NOT (c)-[:ENFORCES]->(:RuleTier) AND NOT (c)-[:IN_BLOC]->(:Bloc)-[:ENFORCES]->(:RuleTier) "
                "RETURN c.code AS country_code, c.name AS name ORDER BY c.code"
            )
        )
        # Categories that have zero RuleTiers
        categories_without_rules = list(
            conn.execute(
                "MATCH (rc:RegCategory) "
                "WHERE NOT (:RuleTier)-[:APPLIES_TO]->(rc) "
                "RETURN rc.code AS category_code, rc.name AS name ORDER BY rc.code"
            )
        )
        conflict_count = list(
            conn.execute("MATCH (:RuleTier)-[c:CONFLICTS_WITH]->(:RuleTier) RETURN count(c) AS cnt")
        )[0]["cnt"]
    finally:
        conn.close()

    formal_missing_evidence = [dict(r) for r in missing_evidence if r.get("rule_verified") is True]
    candidate_missing_evidence = [dict(r) for r in missing_evidence if r.get("rule_verified") is not True]

    formal_missing_last_checked_at: list[dict[str, Any]] = []
    formal_stale_checked_at: list[dict[str, Any]] = []
    candidate_missing_last_checked_at_count = 0
    candidate_stale_checked_at_count = 0
    unknown_effective_date_rules: list[dict[str, Any]] = []
    unknown_effective_date_formal_count = 0
    unknown_effective_date_candidate_count = 0
    stale_effective_dates: list[dict[str, Any]] = []

    for row_raw in all_ev_rows:
        row = dict(row_raw)
        is_formal = row.get("rule_verified") is True
        eff = row.get("effective_date")
        checked = row.get("last_checked_at")

        # 1. Track effective_date separately from last_checked_at (never conflate them)
        eff_str = str(eff).strip() if eff is not None else ""
        if not eff_str or eff_str == "Unknown":
            unknown_effective_date_rules.append({
                "rule_id": row.get("rule_id"),
                "rule_verified": row.get("rule_verified"),
                "jurisdiction": row.get("jurisdiction"),
                "evidence_id": row.get("evidence_id"),
                "provenance_tier": row.get("provenance_tier"),
                "effective_date": eff,
                "last_checked_at": checked,
            })
            if is_formal:
                unknown_effective_date_formal_count += 1
            else:
                unknown_effective_date_candidate_count += 1
        else:
            try:
                eff_day = date.fromisoformat(eff_str[:10])
                eff_age = (ref_day - eff_day).days
                if eff_age > max_age_days:
                    stale_effective_dates.append({**row, "age_days": eff_age})
            except ValueError:
                pass

        # 2. Track last_checked_at freshness separately (never substitute effective_date)
        chk_str = str(checked).strip() if checked is not None else ""
        if not chk_str:
            if is_formal:
                formal_missing_last_checked_at.append({**row, "reason": "missing_last_checked_at"})
            else:
                candidate_missing_last_checked_at_count += 1
        else:
            try:
                chk_day = date.fromisoformat(chk_str[:10])
                age = (ref_day - chk_day).days
                if age > max_age_days:
                    if is_formal:
                        formal_stale_checked_at.append({**row, "age_days": age, "reason": f"checked_older_than_{max_age_days}_days"})
                    else:
                        candidate_stale_checked_at_count += 1
            except ValueError:
                if is_formal:
                    formal_missing_last_checked_at.append({**row, "reason": "invalid_last_checked_at"})
                else:
                    candidate_missing_last_checked_at_count += 1

    formal_stale_rules = formal_missing_last_checked_at + formal_stale_checked_at
    candidate_pending_review = [dict(r) for r in unverified_rules]

    return {
        "db_path": str(db_path),
        "reference_date": ref_day.isoformat(),
        "max_age_days": max_age_days,
        "missing_evidence_count": len(missing_evidence),
        "missing_evidence": [dict(r) for r in missing_evidence],
        "formal_missing_evidence_count": len(formal_missing_evidence),
        "formal_missing_evidence": formal_missing_evidence,
        "candidate_missing_evidence_count": len(candidate_missing_evidence),
        "candidate_missing_evidence": candidate_missing_evidence,
        "invalid_evidence_count": len(invalid_evidence),
        "invalid_evidence": invalid_evidence,
        "formal_invalid_evidence_count": len(formal_invalid_evidence),
        "formal_invalid_evidence": formal_invalid_evidence,
        "candidate_marked_verified_count": len(candidate_marked_verified),
        "candidate_marked_verified": candidate_marked_verified,
        "provenance_tier_counts": provenance_tier_counts,
        "primary_without_exact_quote_count": len(primary_without_exact_quote),
        "primary_without_exact_quote": primary_without_exact_quote,
        "exact_quote_audit_scope": "Field presence only; no comparison with source documents was performed.",
        "candidate_pending_review_count": len(candidate_pending_review),
        "candidate_pending_review": candidate_pending_review[:50],
        "unverified_count": len(unverified_rules),
        "unverified_rules": [dict(r) for r in unverified_rules[:50]],
        "formal_missing_last_checked_at_count": len(formal_missing_last_checked_at),
        "formal_missing_last_checked_at": formal_missing_last_checked_at[:50],
        "formal_stale_checked_at_count": len(formal_stale_checked_at),
        "formal_stale_checked_at": formal_stale_checked_at[:50],
        "candidate_missing_last_checked_at_count": candidate_missing_last_checked_at_count,
        "candidate_stale_checked_at_count": candidate_stale_checked_at_count,
        "missing_last_checked_at_count": len(formal_missing_last_checked_at) + candidate_missing_last_checked_at_count,
        "stale_count": len(formal_stale_rules),
        "stale_rules": formal_stale_rules[:50],
        "unknown_effective_date_count": len(unknown_effective_date_rules),
        "unknown_effective_date_formal_count": unknown_effective_date_formal_count,
        "unknown_effective_date_candidate_count": unknown_effective_date_candidate_count,
        "unknown_effective_date_rules": unknown_effective_date_rules[:50],
        "stale_effective_date_count": len(stale_effective_dates),
        "countries_without_customs_count": len(countries_without_customs),
        "countries_without_customs_sample": [dict(r) for r in countries_without_customs[:20]],
        "categories_without_rules_count": len(categories_without_rules),
        "categories_without_rules": [dict(r) for r in categories_without_rules],
        "conflict_edges": int(conflict_count),
    }


def verify_rule_content_hashes(rules_dir: Path) -> list[dict[str, str]]:
    """Return per-rule canonical SHA-256 digests for all baseline rules."""
    out: list[dict[str, str]] = []
    for rule in load_all_rules(rules_dir):
        payload = json.dumps({k: v for k, v in rule.items() if k != "_file"}, sort_keys=True)
        out.append(
            {
                "id": rule["id"],
                "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            }
        )
    return out
