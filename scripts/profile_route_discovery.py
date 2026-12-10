"""Profile example-network path enumeration on a disposable store copy."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.engine.db import load_queries, open_store, run_query  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--relate", default=shutil.which("relate"), help="Relate CLI 1.6.0")
    args = parser.parse_args()
    if not args.relate:
        parser.error("Relate CLI 1.6.0 not found; install it or pass --relate PATH.")
    links = json.loads((ROOT / "data/illustrative_routes.json").read_text(encoding="utf-8"))["connections"]
    params = {"origin": "PEK", "destination": "LHR", "batch_id": "profile-example", "max_legs": 3, "limit": 51}
    with tempfile.TemporaryDirectory(prefix="packsafe-route-profile-") as tmp:
        db_path = Path(tmp) / "profile.rl"
        shutil.copyfile(ROOT / "store/packsafe.seed.rl", db_path)
        conn = open_store(db_path)
        try:
            for link in links:
                if len(run_query(conn, "create_illustrative_connection", {**link, "batch_id": params["batch_id"]})) != 1:
                    raise ValueError(f"Unknown topology: {link!r}")
            conn.commit()
            timings = []
            for _ in range(5):
                started = time.perf_counter()
                rows = run_query(conn, "discover_illustrative_routes", params)
                timings.append(round((time.perf_counter() - started) * 1000, 3))
        finally:
            conn.close()
        query = "PROFILE " + load_queries()["discover_illustrative_routes"]
        command = [args.relate, "--database", str(db_path), "--read-only", "--mode", "envelope"]
        for name, value in params.items():
            command.extend(["--param", f"{name}={json.dumps(value)}"])
        result = subprocess.run(
            [*command, query], text=True, capture_output=True, check=True,
            env={**os.environ, "DO_NOT_TRACK": "1"},
        )
        envelope = json.loads(result.stdout)
        plan = envelope["plan"]["args"]["string-representation"]
        print(json.dumps({
            "scope": "Invented connections; query timing excludes network creation and compliance evaluation.",
            "connections": len(links),
            "matching_paths": len(rows),
            "query_timings_ms": timings,
            "plan": plan,
        }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
