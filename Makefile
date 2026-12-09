# PackSafe Makefile
# Note: Run `make web` from the repository root so `/store/*.rl` and `/src/engine/queries.json`
# resolve cleanly at http://localhost:$(PORT)/web/ with zero CORS or path traversal issues.

PORT ?= 8765
SEED_DB := store/packsafe.seed.rl
WORK_DB := store/packsafe.work.rl
DEMO_DB := store/packsafe.rl

ifeq ($(OS),Windows_NT)
  PYTHON := $(if $(wildcard .venv/Scripts/python.exe),.venv/Scripts/python.exe,python)
  CP := powershell -NoProfile -Command Copy-Item -Force
  RM := powershell -NoProfile -Command Remove-Item -Force -ErrorAction SilentlyContinue
  ENSURE_WORK_DB = powershell -NoProfile -Command "if (-not (Test-Path '$(WORK_DB)')) { if (Test-Path '$(SEED_DB)') { Copy-Item -Force '$(SEED_DB)' '$(WORK_DB)' } else { Write-Error 'Missing $(SEED_DB). Run make ingest first.'; exit 1 } }"
else
  PYTHON := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
  CP := cp -f
  RM := rm -f
  ENSURE_WORK_DB = @if [ ! -f "$(WORK_DB)" ]; then \
    if [ -f "$(SEED_DB)" ]; then cp -f "$(SEED_DB)" "$(WORK_DB)"; \
    else echo "Missing $(SEED_DB). Run make ingest first." >&2; exit 1; fi; \
  fi
endif

.PHONY: help ingest web wasm-seed demo eval baseline oracle reset reset-all reset-demo test test-smoke verify judge mcp-smoke doctor

CHECK_PYTEST = $(PYTHON) -c "import pytest" 2>/dev/null || { echo "Missing pytest. Install with: uv pip install pytest (or pip install -r requirements.txt)" >&2; exit 1; }

help:
	@echo "PackSafe targets:"
	@echo "  make web         Serve repo root on http://localhost:$(PORT)/web/ (Relate WASM UI)"
	@echo "  make ingest      Build $(SEED_DB) from data/"
	@echo "  make wasm-seed   Export deterministic Cypher seed for browser WASM hydration"
	@echo "  make demo        Run minimal CLI compliance demo against $(WORK_DB)"
	@echo "  make eval        Run automated evaluation suite against $(WORK_DB)"
	@echo "  make baseline    Compare flat keyword baseline vs. PackSafe graph engine"
	@echo "  make oracle      Cross-check PurePythonOracle against PackSafe graph engine"
	@echo "  make reset       Delete session nodes in $(WORK_DB) while keeping learned rules"
	@echo "  make reset-all   Re-initialize $(WORK_DB) from $(SEED_DB)"
	@echo "  make reset-demo  Rebuild $(DEMO_DB) via deterministic preload script"
	@echo "  make test        Run unified pytest suite (checks pytest is installed)"
	@echo "  make test-smoke  Run T0.1 Python + WASM smoke tests"
	@echo "  make judge       Run the full judge verification"

ingest:
	$(PYTHON) -m src.ingest --hybrid --output $(SEED_DB)

wasm-seed:
	$(PYTHON) -m web.export_wasm_seed --db $(SEED_DB) --out web/seed/packsafe.seed.cypher
	$(PYTHON) -m web.export_wasm_seed --db $(DEMO_DB) --out web/seed/packsafe.demo.cypher

web:
	@echo "Serving PackSafe from repo root: http://localhost:$(PORT)/web/"
	$(PYTHON) -m http.server $(PORT)

demo:
	$(ENSURE_WORK_DB)
	$(PYTHON) -m src.engine.demo --db $(WORK_DB)

eval:
	$(ENSURE_WORK_DB)
	$(PYTHON) -m src.eval --db $(WORK_DB)

baseline:
	$(PYTHON) -m src.eval.baseline_vs_graph --db $(SEED_DB)

oracle:
	$(PYTHON) -m src.eval.oracle

reset:
	$(ENSURE_WORK_DB)
	$(PYTHON) -c "from src.engine.db import open_store, reset_session; c = open_store('$(WORK_DB)'); reset_session(c); c.close(); print('Reset session nodes in $(WORK_DB).')"

reset-all:
	$(CP) $(SEED_DB) $(WORK_DB)
	@echo "Restored $(WORK_DB) from $(SEED_DB)."

reset-demo:
	$(PYTHON) -m src.ingest.preload_demo --seed $(SEED_DB) --output $(DEMO_DB)
	@echo "Rebuilt $(DEMO_DB) from $(SEED_DB)."

test-smoke:
	$(PYTHON) -m src.engine.smoke_test
	node web/verify_wasm.mjs

doctor:
	$(PYTHON) -m src.cli doctor

test:
	$(CHECK_PYTEST)
	$(PYTHON) -m pytest -q

mcp-smoke:
	$(CHECK_PYTEST)
	$(ENSURE_WORK_DB)
	$(PYTHON) -m pytest src/mcp_server/test_mcp_server.py -q

verify:
	$(CHECK_PYTEST)
	$(PYTHON) -m src.cli verify --db $(SEED_DB)
	$(PYTHON) -m pytest -q
	node web/verify_wasm.mjs

judge:
	bash scripts/judge-demo.sh
