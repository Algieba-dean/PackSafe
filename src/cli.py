"""Unified CLI for PackSafe: sync, audit-rules, setup, doctor, and verify."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from src.engine import compare_routes, discover_routes, open_store, rule_date_impact
from src.ingest.audit import audit_rules, check_sync_status


def cmd_sync(args: argparse.Namespace) -> int:
    res = check_sync_status(
        db_path=Path(args.db),
        rules_dir=Path(args.rules_dir),
        catalog_path=Path(args.catalog),
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2))
    return 0 if res["in_sync"] else 1


def cmd_audit_rules(args: argparse.Namespace) -> int:
    res = audit_rules(
        db_path=Path(args.db),
        max_age_days=args.max_age_days,
        reference_date=args.ref_date,
    )
    print(json.dumps(res, indent=2))
    strict_failed = (
        res["missing_evidence_count"] > 0
        or res["formal_invalid_evidence_count"] > 0
        or res["candidate_marked_verified_count"] > 0
        or res["formal_missing_last_checked_at_count"] > 0
        or res["formal_stale_checked_at_count"] > 0
        or res["primary_without_exact_quote_count"] > 0
    )
    if args.strict and strict_failed:
        return 1
    if args.require_exact_quotes and res["primary_without_exact_quote_count"]:
        return 1
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    repo_root = Path.cwd().resolve()
    python_exe = sys.executable
    mcp_args = ["-m", "src.mcp_server", "--db", str(repo_root / "store/packsafe.work.rl")]
    if getattr(args, "extended", False):
        mcp_args.append("--extended")
    mcp_entry = {
        "mcpServers": {
            "packsafe": {
                "command": python_exe,
                "args": mcp_args,
                "cwd": str(repo_root),
            }
        }
    }

    checks = {
        "skill_md_exists": (repo_root / "SKILL.md").exists(),
        "seed_db_exists": (repo_root / "store/packsafe.seed.rl").exists(),
        "queries_json_exists": (repo_root / "src/engine/queries.json").exists(),
    }

    written_path: str | None = None
    if args.write:
        if args.agent == "cursor":
            target = repo_root / ".cursor/mcp.json"
        else:
            target = repo_root / ".mcp.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(mcp_entry, indent=2) + "\n", encoding="utf-8")
        written_path = str(target)

    print(
        json.dumps(
            {
                "agent": args.agent,
                "written_to": written_path,
                "checks": checks,
                "mcp_config": mcp_entry,
            },
            indent=2,
        )
    )
    return 0 if all(checks.values()) else 1


def cmd_doctor(_: argparse.Namespace) -> int:
    import relate

    has_pytest = importlib_available("pytest")
    has_hypothesis = importlib_available("hypothesis")
    checks: dict[str, Any] = {
        "python": sys.version.split()[0],
        "relate_db": getattr(relate, "__version__", "unknown"),
        "pytest": has_pytest,
        "hypothesis": has_hypothesis,
        "node": shutil.which("node") is not None,
        "seed_db": Path("store/packsafe.seed.rl").exists(),
        "demo_db": Path("store/packsafe.rl").exists(),
        "queries_json": Path("src/engine/queries.json").exists(),
        "wasm_binary": Path("web/vendor/relate-wasm/relate_bg.wasm").exists(),
        "wasm_seed": Path("web/seed/packsafe.seed.cypher").exists(),
    }
    if checks["node"]:
        v = subprocess.run(["node", "--version"], capture_output=True, text=True, check=False)
        checks["node_version"] = v.stdout.strip()
    ok = all(
        bool(checks[k])
        for k in ("pytest", "node", "seed_db", "demo_db", "queries_json", "wasm_binary", "wasm_seed")
    )
    print(json.dumps({"ok": ok, "checks": checks}, indent=2))
    return 0 if ok else 1


def importlib_available(mod_name: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(mod_name) is not None


_PII_PATTERNS = [
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"),
]
_PII_ALLOWLIST = {"example.com", "packsafe.local", "test@test"}


def _scan_pii(roots: list[Path]) -> list[str]:
    findings: list[str] = []
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix not in {".py", ".js", ".mjs", ".json", ".html", ".md"}:
                continue
            if "vendor" in p.parts or "__pycache__" in p.parts:
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
            for pat in _PII_PATTERNS:
                for m in pat.finditer(text):
                    tok = m.group(0)
                    if any(a in tok for a in _PII_ALLOWLIST):
                        continue
                    findings.append(f"{p}: {tok}")
    return findings


def _verify_benchmark_sha256() -> bool:
    bench_json = Path("data/benchmark_60.json")
    bench_sha = Path("data/benchmark_60.sha256")
    if not bench_json.exists() or not bench_sha.exists():
        return False
    import hashlib

    actual = hashlib.sha256(
        bench_json.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8")
    ).hexdigest()
    expected = bench_sha.read_text(encoding="utf-8").strip().split()[0]
    return actual == expected


def cmd_verify(args: argparse.Namespace) -> int:
    import relate

    db_path = Path(args.db)
    sync_res = check_sync_status(db_path, Path("data/rules"), Path("data/items_catalog.json"))
    benchmark_sha_ok = _verify_benchmark_sha256()
    pii_hits = _scan_pii([Path("src"), Path("data"), Path("web")])

    # README numeric & slogan anti-drift check
    readme = Path("README.md").read_text(encoding="utf-8") if Path("README.md").exists() else ""
    conn = relate.connect(str(db_path), read_only=True)
    try:
        nodes = int(list(conn.execute("MATCH (n) RETURN count(n) AS c"))[0]["c"])
        rels = int(list(conn.execute("MATCH ()-[r]->() RETURN count(r) AS c"))[0]["c"])
        countries = int(list(conn.execute("MATCH (n:Country) RETURN count(n) AS c"))[0]["c"])
        airports = int(list(conn.execute("MATCH (n:Airport) RETURN count(n) AS c"))[0]["c"])
        airlines = int(list(conn.execute("MATCH (n:Airline) RETURN count(n) AS c"))[0]["c"])
        rule_tiers = int(list(conn.execute("MATCH (n:RuleTier) RETURN count(n) AS c"))[0]["c"])
        items = int(list(conn.execute("MATCH (n:Item) RETURN count(n) AS c"))[0]["c"])
    finally:
        conn.close()

    expected_tokens = [
        "packsafe.seed.rl",
        "Search proposes, relationships prove",
        f"{nodes:,}-node",
        f"{rels:,}-edge",
        f"{countries} countries",
        f"{airports:,} airports",
        f"{airlines} airlines",
        f"{rule_tiers} `RuleTier`s",
        f"{items} catalog items",
    ]

    demo_db = Path("store/packsafe.rl")
    if demo_db.exists():
        dconn = relate.connect(str(demo_db), read_only=True)
        try:
            d_nodes = int(list(dconn.execute("MATCH (n) RETURN count(n) AS c"))[0]["c"])
            d_rels = int(list(dconn.execute("MATCH ()-[r]->() RETURN count(r) AS c"))[0]["c"])
        finally:
            dconn.close()
        expected_tokens.append(f"{d_nodes:,}-node / {d_rels:,}-edge preloaded")

    rw_rep_path = Path("docs/real_world_comparison.json")
    if rw_rep_path.exists():
        rw = json.loads(rw_rep_path.read_text(encoding="utf-8"))
        rw_pg = rw["summary"]["packsafe_relate_graph"]
        rw_12 = rw["summary_live_12_subset"]["packsafe_relate_graph"]
        expected_tokens.append(f"{rw_pg['passed']}/{rw['n_cases']}")
        expected_tokens.append(f"{rw_12['passed']}/{rw['summary_live_12_subset']['n_cases']}")

    missing_readme_tokens = [t for t in expected_tokens if t not in readme]
    stale_readme_tokens = [
        t
        for t in ("106 catalog items", "17 countries", "unittest discover")
        if t in readme
    ]
    readme_valid = len(missing_readme_tokens) == 0 and len(stale_readme_tokens) == 0

    judges_path = Path("docs/JUDGES.md")
    judges_text = judges_path.read_text(encoding="utf-8") if judges_path.exists() else ""
    judges_expected = [
        f"{nodes:,} nodes / {rels:,} edges",
        f"{rw_pg['passed']}/{rw['n_cases']}",
        f"{rw_12['passed']}/{rw['summary_live_12_subset']['n_cases']}",
        f"{rw_pg['primary_evidence_traceability']['ratio']}",
    ] if rw_rep_path.exists() else []
    missing_judges_tokens = [t for t in judges_expected if t not in judges_text]
    judges_valid = len(missing_judges_tokens) == 0

    audit_res = audit_rules(db_path)
    evidence_audit_ok = (
        audit_res["missing_evidence_count"] == 0
        and audit_res["formal_invalid_evidence_count"] == 0
        and audit_res["candidate_marked_verified_count"] == 0
        and audit_res["formal_missing_last_checked_at_count"] == 0
        and audit_res["formal_stale_checked_at_count"] == 0
    )
    from src.ingest.validate_rules import validate_rules
    try:
        validate_rules(Path("data/rules"))
        evidence_cache_error = None
    except (OSError, ValueError) as exc:
        evidence_cache_error = str(exc)
    evidence_cache_ok = evidence_cache_error is None

    ok = (
        sync_res["in_sync"]
        and benchmark_sha_ok
        and len(pii_hits) == 0
        and readme_valid
        and judges_valid
        and evidence_audit_ok
        and evidence_cache_ok
    )
    print(
        json.dumps(
            {
                "ok": ok,
                "sha256_in_sync": sync_res["in_sync"],
                "benchmark_sha256_ok": benchmark_sha_ok,
                "pii_findings": pii_hits,
                "readme_valid": readme_valid,
                "readme_missing": missing_readme_tokens,
                "readme_stale": stale_readme_tokens,
                "judges_valid": judges_valid,
                "judges_missing": missing_judges_tokens,
                "evidence_audit_ok": evidence_audit_ok,
                "evidence_cache_ok": evidence_cache_ok,
                "evidence_cache_error": evidence_cache_error,
                "missing_evidence_count": audit_res["missing_evidence_count"],
                "invalid_evidence_count": audit_res["invalid_evidence_count"],
                "provenance_tier_counts": audit_res["provenance_tier_counts"],
                "primary_without_exact_quote_count": audit_res["primary_without_exact_quote_count"],
                "evidence_audit_scope": "Checks field presence and freshness, not source accuracy or quotation.",
            },
            indent=2,
        )
    )
    return 0 if ok else 1


def cmd_replay(args: argparse.Namespace) -> int:
    import tempfile
    from src.engine import check_itinerary_compliance, open_store

    bundle_path = Path(args.input)
    if not bundle_path.exists():
        print(json.dumps({"ok": False, "error": f"Replay input not found: {bundle_path}"}))
        return 1
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    itinerary = bundle.get("itinerary") or {}
    itin_id = str(itinerary.get("id") or "itin_replay")
    traveler_id = str(bundle.get("traveler_id") or "trav_replay")
    trip_payload = {
        "itinerary": {
            "id": itin_id,
            "name": itinerary.get("name") or "Replay Itinerary",
            "legs": itinerary.get("legs") or [],
        },
        "traveler": {"id": traveler_id, "name": "Anonymous Replay Traveler"},
        "bags": bundle.get("bags") or [],
        "items": bundle.get("items") or [],
    }
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_db = Path(tmpdir) / "replay.rl"
        shutil.copy2(args.db, tmp_db)
        conn = open_store(tmp_db)
        try:
            report = check_itinerary_compliance(
                conn,
                itin_id,
                traveler_id,
                trip_date=bundle.get("trip_date"),
                trip_payload=trip_payload,
            )
        finally:
            conn.close()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def cmd_route_diff(args: argparse.Namespace) -> int:
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    conn = open_store(args.db)
    try:
        report = compare_routes(
            conn, traveler=payload["traveler"], bags=payload["bags"],
            items=payload["items"], routes=payload["routes"], trip_date=payload.get("trip_date"),
            existing_traveler_id=payload.get("existing_traveler_id"),
        )
    finally:
        conn.close()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def cmd_rule_impact(args: argparse.Namespace) -> int:
    conn = open_store(args.db, read_only=True)
    try:
        report = rule_date_impact(
            conn, rule_id=args.rule_id, before_date=args.before,
            after_date=args.after, max_candidates=args.max_candidates,
        )
    finally:
        conn.close()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def cmd_discover_routes(args: argparse.Namespace) -> int:
    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    conn = open_store(args.db)
    try:
        report = discover_routes(
            conn, origin=payload["origin"], destination=payload["destination"],
            traveler=payload["traveler"], bags=payload["bags"], items=payload["items"],
            trip_date=payload.get("trip_date"), existing_traveler_id=payload.get("existing_traveler_id"),
            max_legs=payload.get("max_legs", 2), max_candidates=payload.get("max_candidates", 20),
        )
    finally:
        conn.close()
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="packsafe", description="PackSafe CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Check .rl store SHA-256 sync with data/rules & catalog")
    p_sync.add_argument("--db", default="store/packsafe.seed.rl")
    p_sync.add_argument("--rules-dir", default="data/rules")
    p_sync.add_argument("--catalog", default="data/items_catalog.json")
    p_sync.add_argument("--dry-run", action="store_true", default=True)
    p_sync.set_defaults(func=cmd_sync)

    p_audit = sub.add_parser("audit-rules", help="Audit RuleTiers for missing evidence & staleness")
    p_audit.add_argument("--db", default="store/packsafe.seed.rl")
    p_audit.add_argument("--max-age-days", type=int, default=365)
    p_audit.add_argument("--ref-date", default=None)
    p_audit.add_argument("--strict", action="store_true")
    p_audit.add_argument(
        "--require-exact-quotes", action="store_true",
        help="Fail if a primary_excerpt lacks exact_quote (presence only; does not verify the source).",
    )
    p_audit.set_defaults(func=cmd_audit_rules)

    p_setup = sub.add_parser("setup", help="Generate & verify MCP config for Claude or Cursor")
    p_setup.add_argument("--agent", choices=["claude", "cursor"], default="claude")
    p_setup.add_argument("--write", action="store_true")
    p_setup.add_argument("--extended", action="store_true", help="Include --extended in MCP server args")
    p_setup.set_defaults(func=cmd_setup)

    p_doc = sub.add_parser("doctor", help="Check PackSafe environment health")
    p_doc.set_defaults(func=cmd_doctor)

    p_ver = sub.add_parser("verify", help="Verify SHA-256 sync, zero-PII, and README consistency")
    p_ver.add_argument("--db", default="store/packsafe.seed.rl")
    p_ver.set_defaults(func=cmd_verify)

    p_rep = sub.add_parser("replay", help="Replay an anonymous exported checklist bundle JSON")
    p_rep.add_argument("--db", default="store/packsafe.seed.rl")
    p_rep.add_argument("--input", required=True, help="Path to replay_bundle.json")
    p_rep.set_defaults(func=cmd_replay)

    p_route = sub.add_parser("route-diff", help="Compare baggage across routes in rolled-back transactions")
    p_route.add_argument("--db", default="store/packsafe.seed.rl")
    p_route.add_argument("--input", required=True, help="JSON containing traveler, bags, items, routes and optional trip_date")
    p_route.set_defaults(func=cmd_route_diff)

    p_impact = sub.add_parser("rule-impact", help="Compare saved trips around a sourced airline rule's effective date")
    p_impact.add_argument("--db", default="store/packsafe.work.rl", help="Saved-trip graph (opened read-only)")
    p_impact.add_argument("--rule-id", required=True)
    p_impact.add_argument("--before", required=True, help="Date before the rule start (YYYY-MM-DD)")
    p_impact.add_argument("--after", required=True, help="Date on or after the rule start (YYYY-MM-DD)")
    p_impact.add_argument("--max-candidates", type=int, default=50, help="Maximum saved trip/traveler pairs to evaluate")
    p_impact.set_defaults(func=cmd_rule_impact)

    p_discover = sub.add_parser("discover-routes", help="Evaluate invented example connections; not flight schedules")
    p_discover.add_argument("--db", default="store/packsafe.seed.rl")
    p_discover.add_argument("--input", required=True, help="JSON with origin, destination and baggage")
    p_discover.set_defaults(func=cmd_discover_routes)

    args = parser.parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
