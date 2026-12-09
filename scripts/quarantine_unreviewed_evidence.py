"""Quarantine rules without a matching retained verbatim source excerpt."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from src.ingest.verify_evidence import check_cache


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules-dir", type=Path, default=Path("data/rules"))
    parser.add_argument("--cache-dir", type=Path, default=Path("data/evidence_cache"))
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    counts: Counter[str] = Counter()
    changes: list[tuple[Path, dict]] = []
    for path in sorted(args.rules_dir.glob("*.json")):
        if path.name == "topology.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        for rule in data.get("rules", []):
            evidence = rule.get("evidence") or {}
            tier = evidence.get("provenance_tier")
            if tier not in {"primary_excerpt", "candidate_submission"}:
                continue
            if tier == "primary_excerpt" and check_cache(evidence, args.cache_dir)["status"] == "match":
                record = json.loads((args.cache_dir / f"{evidence['id']}.json").read_text(encoding="utf-8"))
                evidence["quote"] = evidence["exact_quote"]
                evidence["verification_status"] = "verbatim_verified"
                evidence["retrieved_at"] = record["retrieved_at"]
                evidence["snapshot_sha256"] = record["snapshot_sha256"]
                evidence["date_basis"] = "stated_effective" if evidence.get("effective_date") not in (None, "", "Unknown") else "retrieved"
                counts["retained_primary"] += 1
            else:
                evidence["policy_summary"] = evidence.get("policy_summary") or evidence.get("quote")
                evidence["quote"] = None
                evidence["exact_quote"] = None
                evidence["provenance_tier"] = "candidate_submission"
                evidence["verification_status"] = "needs_verbatim_review"
                evidence["effective_date"] = "Unknown"
                for field in ("last_checked_at", "reviewed_at", "reviewed_by", "review_method", "retrieved_at", "snapshot_sha256", "date_basis"):
                    evidence.pop(field, None)
                rule["verified"] = False
                counts["quarantined"] += 1
            changed = True
        if changed:
            changes.append((path, data))
    print(json.dumps({"apply": args.apply, "counts": counts, "files": [str(path) for path, _ in changes]}, indent=2))
    if args.apply:
        for path, data in changes:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
