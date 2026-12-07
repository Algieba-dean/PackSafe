"""CLI entrypoint for PackSafe graph ingestion."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.ingest.ingest import run_ingest
from src.ingest.validate_rules import validate_items_catalog, validate_rules


def main() -> None:
    parser = argparse.ArgumentParser(description="PackSafe graph data ingestion and validation.")
    parser.add_argument(
        "--rules-dir",
        type=Path,
        default=Path("data/rules"),
        help="Path to rules directory (default: data/rules)",
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=Path("data/items_catalog.json"),
        help="Path to items catalog JSON (default: data/items_catalog.json)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("store/packsafe.seed.rl"),
        help="Output Relate .rl file path (default: store/packsafe.seed.rl)",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Run rule interval and catalog validation without writing to .rl",
    )
    parser.add_argument(
        "--hybrid",
        action="store_true",
        help="Compute and store fastembed vector embeddings on :Item nodes and create item_vec vector index.",
    )
    args = parser.parse_args()

    if args.validate_only:
        result = {
            "rules": validate_rules(args.rules_dir),
            "items": validate_items_catalog(args.catalog, args.rules_dir),
        }
        print(json.dumps(result, indent=2))
        return

    summary = run_ingest(
        rules_dir=args.rules_dir,
        catalog_path=args.catalog,
        output_db_path=args.output,
        hybrid=args.hybrid,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
