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
    if args.strict and (res["missing_evidence_count"] > 0 or res["stale_count"] > 0):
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

    checks: dict[str, Any] = {
        "python": sys.version.split()[0],
        "relate_db": getattr(relate, "__version__", "unknown"),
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
        for k in ("node", "seed_db", "demo_db", "queries_json", "wasm_binary", "wasm_seed")
    )
    print(json.dumps({"ok": ok, "checks": checks}, indent=2))
    return 0 if ok else 1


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


def cmd_verify(args: argparse.Namespace) -> int:
    import relate

    db_path = Path(args.db)
    sync_res = check_sync_status(db_path, Path("data/rules"), Path("data/items_catalog.json"))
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
        f"{items} catalog items",
    ]
    missing_readme_tokens = [t for t in expected_tokens if t not in readme]
    stale_readme_tokens = [t for t in ("106 catalog items", "17 countries") if t in readme]
    readme_valid = len(missing_readme_tokens) == 0 and len(stale_readme_tokens) == 0

    audit_res = audit_rules(db_path)
    evidence_audit_ok = (
        audit_res["missing_evidence_count"] == 0
        and audit_res["invalid_evidence_count"] == 0
    )

    ok = sync_res["in_sync"] and len(pii_hits) == 0 and readme_valid and evidence_audit_ok
    print(
        json.dumps(
            {
                "ok": ok,
                "sha256_in_sync": sync_res["in_sync"],
                "pii_findings": pii_hits,
                "readme_valid": readme_valid,
                "readme_missing": missing_readme_tokens,
                "readme_stale": stale_readme_tokens,
                "evidence_audit_ok": evidence_audit_ok,
                "missing_evidence_count": audit_res["missing_evidence_count"],
                "invalid_evidence_count": audit_res["invalid_evidence_count"],
            },
            indent=2,
        )
    )
    return 0 if ok else 1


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

    args = parser.parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
