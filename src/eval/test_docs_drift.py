"""Anti-drift verification tests for README, benchmark SHA-256, and store sync."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_docs_and_store_anti_drift() -> None:
    """Run `python -m src.cli verify --db store/packsafe.seed.rl` and assert ok=true."""
    proc = subprocess.run(
        [sys.executable, "-m", "src.cli", "verify", "--db", "store/packsafe.seed.rl"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Anti-drift verify failed:\n{proc.stdout}\n{proc.stderr}"


def test_no_unittest_imports_in_test_suite() -> None:
    """All test_*.py files under src/ must use pure pytest (no unittest.TestCase)."""
    import re

    pattern = re.compile(r"^\s*import unittest\b|\(\s*unittest\.TestCase\s*\)", re.MULTILINE)
    for p in sorted(Path("src").rglob("test_*.py")):
        text = p.read_text(encoding="utf-8")
        assert not pattern.search(text), f"{p} still uses unittest.TestCase"
