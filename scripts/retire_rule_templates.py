"""Retire generated, unverified rule templates without removing source files."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rules-dir", type=Path, default=Path("data/rules"))
    parser.add_argument("--apply", action="store_true", help="Write the filtered rule files")
    args = parser.parse_args()
    changes = []
    for path in sorted(args.rules_dir.glob("*.json")):
        if path.name == "topology.json":
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        rules = data.get("rules", [])
        retired = [rule for rule in rules if (rule.get("evidence") or {}).get("provenance_tier") == "baseline_template"]
        if not retired:
            continue
        if any(rule.get("verified") is not False for rule in retired):
            raise ValueError(f"{path}: refusing to retire a template not explicitly marked unverified")
        data["rules"] = [rule for rule in rules if (rule.get("evidence") or {}).get("provenance_tier") != "baseline_template"]
        changes.append((path, data, len(retired)))
    print(json.dumps({"apply": args.apply, "files": {str(path): count for path, _, count in changes}}, indent=2))
    if args.apply:
        for path, data, _ in changes:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
