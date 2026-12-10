#!/usr/bin/env bash
set -euo pipefail

START_TS=$(date +%s)
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

MODE="full"
if [ "${1:-}" = "--quick" ]; then
  MODE="quick"
fi

if [ -n "${PACKSAFE_PYTHON:-}" ]; then
  PY="$PACKSAFE_PYTHON"
elif [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
elif [ -x ".venv/Scripts/python.exe" ]; then
  PY=".venv/Scripts/python.exe"
elif command -v python3 >/dev/null 2>&1; then
  PY="python3"
else
  PY="python"
fi

if ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 11) or sys.version_info.releaselevel != "final")'; then
  echo "ERROR: PackSafe requires a stable Python 3.11 or newer (pre-releases are unsupported); found $("$PY" --version 2>&1)." >&2
  exit 1
fi
if ! "$PY" -c 'from importlib.metadata import version; import sys; sys.exit(version("relate-db") != "1.6.0")' 2>/dev/null; then
  echo "ERROR: PackSafe requires relate-db==1.6.0 in $PY." >&2
  echo "Create or update the environment: python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt" >&2
  echo "Or set PACKSAFE_PYTHON to the Python executable of an existing compatible environment." >&2
  exit 1
fi
if ! "$PY" -c 'import pypdf' 2>/dev/null; then
  echo "ERROR: Missing pypdf in $PY; the evidence audit needs the project dependencies." >&2
  echo "Install them with: $PY -m pip install -r requirements.txt" >&2
  exit 1
fi

echo "============================================================"
echo " PackSafe — Judge Verification & Demo (mode=$MODE)"
echo " Python: $("$PY" --version 2>&1)"
echo "============================================================"

echo ""
echo "[1/4] SHA-256 Manifest Sync + Evidence Provenance + Zero-PII..."
"$PY" -m src.cli verify --db store/packsafe.seed.rl
"$PY" -m src.ingest.verify_evidence --cache --strict

echo ""
echo "[1b] Verifying benchmark_60.json SHA-256..."
"$PY" -c "import hashlib, pathlib; expected=pathlib.Path('data/benchmark_60.sha256').read_text(encoding='utf-8').strip().split()[0]; actual=hashlib.sha256(pathlib.Path('data/benchmark_60.json').read_text(encoding='utf-8').replace('\r\n', '\n').encode('utf-8')).hexdigest(); assert actual==expected, f'{actual} != {expected}'; print('benchmark_60.json SHA-256 OK:', actual)"

if [ "$MODE" = "quick" ]; then
  echo ""
  echo "[2/2] Quick Judge Experiment (Recheck -> Preview -> Apply -> Missing Evidence -> Synthetic Split -> Safe Stop)..."
  "$PY" -m src.engine.judge_experiment --db store/packsafe.seed.rl
  END_TS=$(date +%s)
  ELAPSED=$((END_TS - START_TS))
  echo "QUICK EXPERIMENT PASSED in ${ELAPSED}s! Run 'bash scripts/judge-demo.sh' without --quick for full verification."
  exit 0
fi

echo ""
echo "[2/4] Informational 36-Case, 24-Case and 8-Case Internal Regressions..."
echo "The 36-case labels are frozen and include quarantined evidence; its strict gate currently fails."
"$PY" -m src.eval.internal_36 --db store/packsafe.seed.rl
"$PY" -m src.eval.real_world_12 --db store/packsafe.seed.rl
"$PY" -m src.eval.same_evidence_eval --db store/packsafe.seed.rl

echo ""
echo "[3/4] @relate/relate-wasm@1.6.0 Browser Parity Check..."
if command -v node >/dev/null 2>&1; then
  node web/verify_wasm.mjs
else
  echo "SKIP: node not found in PATH"
fi

echo ""
echo "[4/4] Running Full Pytest Suite (Graph Constraints, Neo4j 5.x Compat, Boundary Safety, MCP)..."
if ! "$PY" -c "import pytest" 2>/dev/null; then
  echo "ERROR: Missing pytest. Install with: uv pip install pytest (or pip install -r requirements.txt)" >&2
  exit 1
fi
"$PY" -m pytest -q

END_TS=$(date +%s)
ELAPSED=$((END_TS - START_TS))
echo ""
echo "============================================================"
echo " INTEGRATION CHECKS PASSED in ${ELAPSED}s; benchmark mismatches are reported above."
echo " Live Relate WASM Workbench: https://algieba-dean.github.io/PackSafe/"
echo " Judge Guide: docs/JUDGES.md | MCP Transcript: docs/mcp-session.md"
echo "============================================================"
